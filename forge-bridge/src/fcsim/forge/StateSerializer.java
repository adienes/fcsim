package fcsim.forge;

import com.google.common.collect.Multiset;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import forge.ai.ComputerUtilMana;
import forge.card.CardStateName;
import forge.card.MagicColor;
import forge.game.CardTraitBase;
import forge.game.Game;
import forge.game.GameEntity;
import forge.game.GameLogEntry;
import forge.game.card.Card;
import forge.game.card.CardCollection;
import forge.game.card.CardCollectionView;
import forge.game.card.CardFactory;
import forge.game.card.CardState;
import forge.game.card.CardTraitChanges;
import forge.game.card.CounterType;
import forge.game.card.ICardTraitChanges;
import forge.game.combat.Combat;
import forge.game.keyword.KeywordInterface;
import forge.game.phase.PhaseHandler;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;
import forge.game.spellability.SpellAbilityStackInstance;
import forge.game.spellability.TargetChoices;
import forge.game.zone.ZoneType;
import forge.item.IPaperCard;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collection;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.TreeMap;
import java.util.WeakHashMap;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Serializes the Forge Game state from a specific seat's perspective (respecting hidden info).
 */
public final class StateSerializer {
    private StateSerializer() {}

    /**
     * Every player of the game, those who are out included, from this one on in turn order. What a pilot is shown starts
     * from its own seat: until 2026-12-22 each of the four saw the same player listed first, and Haiku sent 41-54% of its
     * attacks there with three opponents to choose from.
     */
    static List<Player> fromSeat(Game game, Player viewer) {
        List<Player> players = new ArrayList<>(game.getRegisteredPlayers());
        if (!game.getTurnOrder().isDefaultDirection()) {
            Collections.reverse(players);
        }
        Collections.rotate(players, -players.indexOf(viewer));
        return players;
    }

    public static JsonObject serialize(Game game, Player viewer, int lastLogIndex) {
        JsonObject root = new JsonObject();
        PhaseHandler ph = game.getPhaseHandler();
        Player active = ph.getPlayerTurn();
        Player priority = ph.getPriorityPlayer();

        root.addProperty("turn", ph.getTurn());
        // the round as the tracker counts it, extra turns not counted (until 2026-12-19 the active player's own turn count)
        int round = GameTracker.roundOf(game);
        root.addProperty("round", round > 0 ? round : active != null ? active.getTurn() : 0);
        if (active != null && active.isExtraTurn()) {
            root.addProperty("extra_turn", true);
        }
        root.addProperty("phase", ph.getPhase() != null ? ph.getPhase().name() : "NONE");
        root.addProperty("active_player", active != null ? active.getName() : "");
        root.addProperty("priority_player", priority != null ? priority.getName() : "");
        root.addProperty("viewer", viewer.getName());
        root.addProperty("is_your_turn", active != null && active.equals(viewer));

        JsonArray playersArr = new JsonArray();
        for (Player p : fromSeat(game, viewer)) {
            playersArr.add(serializePlayer(p, viewer));
        }
        root.add("players", playersArr);

        // Viewer's hand with full card text
        JsonArray handArr = new JsonArray();
        for (Card c : viewer.getCardsIn(ZoneType.Hand)) {
            handArr.add(serializeCardFull(c));
        }
        root.add("hand", handArr);

        // Cards in exile that viewer currently has permission to play (Gandalf, Jeska's Will, Foretell, Adventure, etc.)
        JsonArray playableExileArr = new JsonArray();
        for (Card c : game.getCardsIn(ZoneType.Exile)) {
            try {
                if (!c.mayPlay(viewer).isEmpty()) {
                    JsonObject eo = c.isFaceDown() && mayLook(c, viewer) ? serializeFaceDownFull(c, viewer) : serializeCardFull(c);
                    if (c.getOwner() != null && !c.getOwner().equals(viewer)) {
                        eo.addProperty("owner", c.getOwner().getName());
                    }
                    playableExileArr.add(eo);
                }
            } catch (Exception ignored) {
                // Defensive: skip cards whose static mayPlay check throws during state serialization
            }
        }
        if (playableExileArr.size() > 0) {
            root.add("playable_exile", playableExileArr);
        }

        // Current stack (top first)
        JsonArray stackArr = new JsonArray();
        for (SpellAbilityStackInstance si : game.getStack()) {
            JsonObject item = new JsonObject();
            item.addProperty("id", si.getId());
            Card src = si.getSourceCard();
            item.addProperty("source", src != null ? src.getName() : "");
            Player ctrl = si.getActivatingPlayer();
            item.addProperty("controller", ctrl != null ? ctrl.getName() : "");
            item.addProperty("is_spell", si.isSpell());
            item.addProperty("is_trigger", si.isTrigger());
            item.addProperty("description", clip(si.getStackDescription(), 260));
            if (si.isSpell() && src != null && !src.isFaceDown()) {
                // a permanent spell's description is its name: the text is what a player deciding to respond needs
                item.addProperty("text", clip(src.getOracleText(), CARD_TEXT));
            }
            TargetChoices tc = si.getTargetChoices();
            if (tc != null && !tc.isEmpty()) {
                JsonArray tgts = new JsonArray();
                for (Player tp : tc.getTargetPlayers()) {
                    tgts.add(tp.getName());
                }
                for (Card tcCard : tc.getTargetCards()) {
                    String tCtrl = tcCard.getController() != null ? tcCard.getController().getName() + "'s " : "";
                    tgts.add(tCtrl + tcCard.getName());
                }
                for (SpellAbility ts : tc.getTargetSpells()) {
                    String tCtrl = ts.getActivatingPlayer() != null ? ts.getActivatingPlayer().getName() + "'s " : "";
                    String tName = ts.getHostCard() != null ? ts.getHostCard().getName() : "ability";
                    tgts.add(tCtrl + tName + " (on stack)");
                }
                if (tgts.size() > 0) {
                    item.add("targets", tgts);
                }
            }
            stackArr.add(item);
        }
        root.add("stack", stackArr);

        // Combat state if currently in combat
        Combat combat = ph.getCombat();
        if (combat != null && !combat.getAttackers().isEmpty()) {
            JsonArray atkArr = new JsonArray();
            for (Map.Entry<Card, GameEntity> entry : combat.getAttackersAndDefenders().entrySet()) {
                Card atk = entry.getKey();
                GameEntity def = entry.getValue();
                JsonObject ao = new JsonObject();
                ao.addProperty("attacker_id", atk.getId());
                ao.addProperty("attacker", atk.getName());
                ao.addProperty("controller", atk.getController().getName());
                ao.addProperty("power", atk.getNetPower());
                ao.addProperty("toughness", atk.getNetToughness());
                ao.addProperty("defender", def != null ? def.getName() : "");
                JsonArray blkArr = new JsonArray();
                for (Card blk : combat.getBlockers(atk)) {
                    blkArr.add(blk.getName() + " (" + blk.getNetPower() + "/" + blk.getNetToughness() + ")");
                }
                ao.add("blockers", blkArr);
                // blocked stays blocked when its blockers leave (no damage to the player without trample): until 2026-12-19
                // such an attacker read "(unblocked)"
                ao.addProperty("blocked", combat.isBlocked(atk));
                atkArr.add(ao);
            }
            root.add("combat", atkArr);
        }

        // Recent game log entries since lastLogIndex (capped to last 20)
        List<GameLogEntry> entries = game.getGameLog().getAllEntries();
        int total = entries.size();
        int start = Math.max(Math.max(0, lastLogIndex), total - 60); // since the pilot's last question; was 20
        JsonArray logArr = new JsonArray();
        for (int i = start; i < total; i++) {
            String msg = entries.get(i).message();
            // tapping for mana and step changes ("Caesar's End step") took most of the twelve events shown at a time
            // (until 2026-12-19); the state says what step it is, and a new turn is still an event
            forge.game.GameLogEntryType type = entries.get(i).type();
            if (msg != null && !msg.isEmpty() && type != forge.game.GameLogEntryType.MANA && type != forge.game.GameLogEntryType.PHASE) {
                logArr.add(clip(msg, 220));
            }
        }
        root.add("recent_log", logArr);
        root.addProperty("log_size", total);

        return root;
    }

    private static JsonObject serializePlayer(Player p, Player viewer) {
        boolean isViewer = p.equals(viewer);
        JsonObject po = new JsonObject();
        po.addProperty("name", p.getName());
        po.addProperty("life", p.getLife());
        if (p.getStartingLife() != 40) {
            po.addProperty("starting_life", p.getStartingLife()); // what nobody expects of Commander is told
        }
        po.addProperty("alive", !p.hasLost());
        po.addProperty("hand_count", p.getCardsIn(ZoneType.Hand).size());
        po.addProperty("library_count", p.getCardsIn(ZoneType.Library).size());
        po.addProperty("lands_played_this_turn", p.getLandsPlayedThisTurn());
        po.addProperty("max_land_plays", p.getMaxLandPlays());

        // Counters on player (poison, energy, experience, etc.)
        JsonObject pcounters = new JsonObject();
        for (Multiset.Entry<CounterType> e : p.getCounters().entrySet()) {
            if (e.getCount() > 0) {
                pcounters.addProperty(e.getElement().getName(), e.getCount());
            }
        }
        if (pcounters.size() > 0) {
            po.add("counters", pcounters);
        }

        // Commander damage taken
        JsonObject cmdDmg = new JsonObject();
        for (Map.Entry<Card, Integer> e : p.getCommanderDamage()) {
            if (e.getValue() != null && e.getValue() > 0) {
                cmdDmg.addProperty(e.getKey().getName(), e.getValue());
            }
        }
        if (cmdDmg.size() > 0) {
            po.add("commander_damage_taken", cmdDmg);
        }

        // Command zone
        JsonArray cmdArr = new JsonArray();
        JsonArray effects = new JsonArray();
        for (Card c : p.getCardsIn(ZoneType.Command)) {
            if (c.isImmutable()) {
                // an effect: one a card made (Surge to Victory's, an emblem) is shown with its text; the game's own rules
                // effects ("Commander Effect", made by no card) are not: until 2026-12-19 every command zone listed one
                if (c.getEffectSource() != null || c.isEmblem()) {
                    effects.add(c.getName() + ": " + clip(c.getOracleText().isEmpty() ? String.join(" ", abilityTexts(c)) : c.getOracleText(), 400));
                }
                continue;
            }
            JsonObject co = serializeCardBrief(c);
            co.addProperty("times_cast", p.getCommanderCast(c));
            co.addProperty("text", clip(c.getOracleText(), CARD_TEXT));
            cmdArr.add(co);
        }
        po.add("command_zone", cmdArr);
        if (effects.size() > 0) {
            po.add("effects", effects);
        }
        int extraTurns = p.getGame().getPhaseHandler().getExtraTurnForPlayer(p);
        if (extraTurns > 0) {
            po.addProperty("extra_turns", extraTurns); // owed to this player: until 2026-12-19 nowhere in the state
        }

        // Battlefield
        JsonArray bfArr = new JsonArray();
        int untappedLands = 0;
        int totalLands = 0;
        for (Card c : p.getCardsIn(ZoneType.Battlefield)) {
            if (c.isLand()) {
                totalLands++;
                if (!c.isTapped()) untappedLands++;
            }
            bfArr.add(serializePermanent(c, viewer));
        }
        po.add("battlefield", bfArr);
        po.addProperty("lands_total", totalLands);
        po.addProperty("lands_untapped", untappedLands);

        // The mana the player can make now, from lands and everything else, and for the viewer each source and what it
        // adds. Pilots counted untapped lands: Haiku passed at 4% of its stops where it could pay for a spell it was
        // offered, saying it had no mana (Sonnet 2%; 2026-12-19 suites), as with two Talismans' {U}{U} for Narset's Reversal.
        try {
            po.addProperty("mana_available", ComputerUtilMana.getAvailableManaEstimate(p, true));
            if (isViewer) {
                JsonArray sources = new JsonArray();
                for (Card c : CardCollection.combine(p.getCardsIn(ZoneType.Battlefield), p.getCardsIn(ZoneType.Command))) {
                    List<String> adds = new ArrayList<>();
                    for (SpellAbility ma : c.getManaAbilities()) {
                        ma.setActivatingPlayer(p);
                        if (ma.canPlay() && !ma.isForbidden(p)) {
                            adds.add(clip(ma.getDescription().replace("CARDNAME", c.getName()), 140));
                        }
                    }
                    if (!adds.isEmpty()) {
                        sources.add(c.getName() + ": " + String.join(" / ", adds));
                    }
                }
                if (sources.size() > 0) {
                    po.add("mana_sources", sources);
                }
            }
        } catch (Exception ignored) {
            // a mana ability whose check throws outside a payment leaves the estimate out, not the state
        }

        // Graveyard (names for backward compatibility + compact type/mv details, capped to 25 most recent)
        CardCollectionView gy = p.getCardsIn(ZoneType.Graveyard);
        JsonArray gyArr = new JsonArray();
        JsonArray gyDetArr = new JsonArray();
        int gyStart = Math.max(0, gy.size() - 25);
        for (int i = gyStart; i < gy.size(); i++) {
            Card gc = gy.get(i);
            gyArr.add(gc.getName());
            JsonObject gd = new JsonObject();
            gd.addProperty("name", gc.getName());
            gd.addProperty("types", gc.getType().toString());
            gd.addProperty("mana_value", gc.getCMC());
            gyDetArr.add(gd);
        }
        po.add("graveyard", gyArr);
        if (gyDetArr.size() > 0) {
            po.add("graveyard_details", gyDetArr);
        }
        po.addProperty("graveyard_count", gy.size());

        // Visible exile
        CardCollectionView ex = p.getCardsIn(ZoneType.Exile);
        JsonArray exArr = new JsonArray();
        int exStart = Math.max(0, ex.size() - 15);
        for (int i = exStart; i < ex.size(); i++) {
            Card c = ex.get(i);
            String counted = c.isFaceDown() ? "" : countersOf(c); // suspend's time counters: when it comes back
            exArr.add(knownName(c, viewer) + (counted.isEmpty() ? "" : " (" + counted + ")")); // a face-down card is there for all to see, its name only for some
        }
        if (exArr.size() > 0) {
            po.add("exile", exArr);
        }

        // Floating mana (ManaPool does not override toString() cleanly)
        if (!p.getManaPool().isEmpty()) {
            StringBuilder mp = new StringBuilder();
            byte[] cols = {MagicColor.WHITE, MagicColor.BLUE, MagicColor.BLACK, MagicColor.RED, MagicColor.GREEN};
            String[] syms = {"W", "U", "B", "R", "G"};
            int coloredSum = 0;
            for (int i = 0; i < cols.length; i++) {
                int amt = p.getManaPool().getAmountOfColor(cols[i]);
                if (amt > 0) {
                    if (mp.length() > 0) mp.append(" ");
                    mp.append(amt).append(syms[i]);
                    coloredSum += amt;
                }
            }
            int colorless = p.getManaPool().totalMana() - coloredSum;
            if (colorless > 0) {
                if (mp.length() > 0) mp.append(" ");
                mp.append(colorless).append("C");
            }
            if (mp.length() > 0) {
                mp.append(" (total ").append(p.getManaPool().totalMana()).append(")");
                po.addProperty("mana_pool", mp.toString());
            }
        }

        return po;
    }

    public static JsonObject serializeCardFull(Card c) {
        JsonObject o = serializeCardBrief(c);
        o.addProperty("oracle_text", clip(c.getOracleText(), CARD_TEXT));
        // A card with more than one face: each with its own cost and text. Until 2026-12-19 a split card showed its halves'
        // costs added up (Dusk // Dawn "{5}{W}{W}{W}{W}") and an adventure card only its creature (no Flameshape).
        List<CardStateName> parts = new ArrayList<>();
        if (c.isSplitCard() && c.hasState(CardStateName.LeftSplit) && c.hasState(CardStateName.RightSplit)) {
            parts.add(CardStateName.LeftSplit);
            parts.add(CardStateName.RightSplit);
        } else if (!c.isFaceDown()) {
            for (CardStateName n : List.of(CardStateName.Secondary, CardStateName.Backside)) {
                if (c.hasState(n)) parts.add(n);
            }
            if (!parts.isEmpty()) parts.add(0, CardStateName.Original);
        }
        if (!parts.isEmpty()) {
            JsonArray faces = new JsonArray();
            List<String> costs = new ArrayList<>();
            for (CardStateName n : parts) {
                CardState face = c.getState(n);
                JsonObject fo = new JsonObject();
                fo.addProperty("name", face.getName());
                String cost = face.getManaCost() != null ? face.getManaCost().toString() : "";
                fo.addProperty("mana_cost", cost);
                fo.addProperty("types", face.getType().toString());
                fo.addProperty("oracle_text", clip(face.getOracleText(), CARD_TEXT));
                faces.add(fo);
                costs.add(cost);
            }
            o.add("faces", faces);
            if (c.isSplitCard()) {
                o.addProperty("mana_cost", String.join(" // ", costs));
            }
        }
        if (c.isCreature()) {
            o.addProperty("power", c.getNetPower());
            o.addProperty("toughness", c.getNetToughness());
        }
        return o;
    }

    /** A card's keywords as a card would print them: until 2026-12-25 a pilot read "Disturb:3 W W" and "Backup:2:BackupAbility". */
    static List<String> keywords(Card c) {
        List<String> told = new ArrayList<>();
        for (KeywordInterface kw : c.getKeywords()) {
            String s = kw.getTitle();
            if (s != null && !s.isEmpty() && s.length() <= 32 && s.indexOf(':') < 0) { // what Forge has only for itself keeps its colons
                told.add(s);
            }
        }
        return told;
    }

    /** A card's counters, "time 3, +1/+1 2", or "". */
    static String countersOf(Card c) {
        List<String> out = new ArrayList<>();
        for (Multiset.Entry<CounterType> e : c.getCounters().entrySet()) {
            if (e.getCount() > 0) {
                out.add(e.getElement().getName().toLowerCase() + " " + e.getCount());
            }
        }
        return String.join(", ", out);
    }

    /**
     * What a permanent can do beyond its printed text: what a copy was given ("except it has ..."), and what a spell or an ability
     * gave it. What it has from another permanent is said by that one. Until 2026-12-25 a Progenitor Mimic was the creature
     * it copied, without a word of the tokens to come.
     */
    static List<String> gained(Card c) {
        List<CardTraitBase> more = new ArrayList<>();
        if (!c.getCloneStates().isEmpty() && !c.isFaceDown()) {
            printed(c).ifPresent(printed ->
                    traits(c.getCurrentState()).stream().filter(t -> t.isIntrinsic() && !printed.contains(written(t))).forEach(more::add));
        }
        for (ICardTraitChanges given : c.getChangedCardTraits().column(0L).values()) { // the others are by a permanent's static ability
            if (given instanceof CardTraitChanges changes) {
                for (Collection<? extends CardTraitBase> some : Arrays.asList(changes.getAbilities(), changes.getTriggers(), changes.getStaticAbilities(), changes.getReplacements())) {
                    if (some != null) {
                        more.addAll(some);
                    }
                }
            }
        }
        List<String> out = new ArrayList<>();
        for (CardTraitBase t : more) {
            String said = t.getKeyword() != null ? "" : t.toString(); // keywords are listed by themselves
            if (!said.isEmpty() && !out.contains(said)) {
                out.add(said);
            }
        }
        return out;
    }

    private static final Map<String, Optional<Set<String>>> PRINTED = new ConcurrentHashMap<>();

    /** The abilities and keywords of the card of this name, if there is such a card. Of a copied Grizzly Bears, which has none,
     *  nothing it had kept was told, until 2026-12-25. */
    private static Optional<Set<String>> printed(Card c) {
        return PRINTED.computeIfAbsent(c.getName(), name -> {
            IPaperCard paper = BridgeMain.lookupCard(name);
            if (paper == null) {
                return Optional.empty();
            }
            Card card = CardFactory.getCard(paper, c.getOwner(), c.getGame());
            Set<String> said = new HashSet<>();
            for (CardStateName state : card.getStates()) {
                traits(card.getState(state)).forEach(t -> said.add(written(t)));
                card.getState(state).getIntrinsicKeywords().forEach(k -> said.add(k.getOriginal()));
            }
            return Optional.of(said);
        });
    }

    /** What an ability is, whatever the card is called that has it. */
    private static String written(CardTraitBase t) {
        return new TreeMap<>(t.getOriginalMapParams()).toString();
    }

    /** The abilities of a card that is in play. */
    private static List<CardTraitBase> traits(CardState state) {
        List<CardTraitBase> all = new ArrayList<>();
        state.getTriggers().forEach(all::add);
        state.getStaticAbilities().forEach(all::add);
        state.getSpellAbilities().stream().filter(sa -> !sa.isSpell()).forEach(all::add);
        state.getReplacementEffects().forEach(all::add);
        return all;
    }

    /** The texts of a card's abilities, for an effect with no oracle text of its own. */
    static List<String> abilityTexts(Card c) {
        List<String> out = new ArrayList<>();
        c.getTriggers().forEach(t -> { if (!t.toString().isEmpty()) out.add(t.toString()); });
        c.getStaticAbilities().forEach(st -> { if (!st.toString().isEmpty()) out.add(st.toString()); });
        c.getReplacementEffects().forEach(r -> { if (!r.toString().isEmpty()) out.add(r.toString()); });
        return out;
    }

    /** A face-down card as a viewer who may look at it knows it: its own name, cost, types and text, not a 2/2's. */
    static JsonObject serializeFaceDownFull(Card c, Player viewer) {
        CardState face = c.getState(CardStateName.Original);
        JsonObject o = new JsonObject();
        o.addProperty("id", c.getId());
        o.addProperty("name", knownName(c, viewer));
        o.addProperty("mana_cost", face.getManaCost() != null ? face.getManaCost().toString() : "");
        o.addProperty("mana_value", face.getManaCost() != null ? face.getManaCost().getCMC() : 0);
        o.addProperty("types", face.getType().toString());
        o.addProperty("oracle_text", clip(face.getOracleText(), CARD_TEXT));
        if (face.getType().isCreature()) {
            o.addProperty("power", face.getBasePower());
            o.addProperty("toughness", face.getBaseToughness());
        }
        return o;
    }

    public static JsonObject serializeCardBrief(Card c) {
        JsonObject o = new JsonObject();
        o.addProperty("id", c.getId());
        o.addProperty("name", c.getName());
        o.addProperty("mana_cost", c.getManaCost() != null ? c.getManaCost().toString() : "");
        o.addProperty("mana_value", c.getCMC());
        o.addProperty("types", c.getType().toString());
        if (c.isCommander()) {
            o.addProperty("is_commander", true);
        }
        return o;
    }

    /** As much of a card's text as is shown: at 400 the last ability of a long card was cut off. */
    static final int CARD_TEXT = 900;

    public static JsonObject serializePermanent(Card c, Player viewer) {
        JsonObject o = new JsonObject();
        o.addProperty("id", c.getId());
        o.addProperty("name", knownName(c, viewer));
        o.addProperty("types", c.getType().toString());
        if (!c.isFaceDown() && !c.getOracleText().isEmpty()) {
            // what it does: the prompt shows it once a conversation (agent.py); until 2026-12-19 a permanent was its name
            o.addProperty("text", clip(c.getOracleText(), CARD_TEXT));
        } else if (c.isFaceDown() && known(c, viewer)) {
            o.addProperty("text", "Face down, a 2/2 without abilities. Face up: " + clip(c.getState(CardStateName.Original).getOracleText(), CARD_TEXT));
        }
        JsonArray gained = new JsonArray();
        gained(c).forEach(gained::add);
        if (gained.size() > 0) {
            o.add("gained", gained);
        } else if (!c.isFaceDown() && traits(c.getCurrentState()).isEmpty() && c.getKeywords().isEmpty() && printed(c).filter(own -> !own.isEmpty()).isPresent()) {
            o.addProperty("lost_abilities", true);
        }
        if (c.isTapped()) o.addProperty("tapped", true);
        if (c.isCommander()) o.addProperty("is_commander", true);
        if (c.isGoaded()) { // attacks each combat, not its goader if it can: until 2026-12-19 not shown
            List<String> by = new ArrayList<>();
            c.getGoaded().forEach(gp -> by.add(gp.getName()));
            o.addProperty("goaded_by", String.join(", ", by));
        }
        if (c.isCreature()) {
            o.addProperty("power", c.getNetPower());
            o.addProperty("toughness", c.getNetToughness());
            if (c.isSick()) o.addProperty("sick", true);
            if (c.isEquipped()) {
                JsonArray eqArr = new JsonArray();
                for (Card eq : c.getEquippedBy()) {
                    eqArr.add(eq.getName());
                }
                if (eqArr.size() > 0) o.add("equipped_by", eqArr);
            }
        }
        GameEntity attachedTo = c.getEntityAttachedTo();
        if (attachedTo != null) {
            o.addProperty("attached_to", attachedTo.getName());
            o.addProperty("attached_to_id", attachedTo.getId());
        }
        JsonArray kwArr = new JsonArray();
        keywords(c).forEach(kwArr::add);
        if (kwArr.size() > 0) o.add("keywords", kwArr);

        JsonObject cnts = new JsonObject();
        for (Multiset.Entry<CounterType> e : c.getCounters().entrySet()) {
            if (e.getCount() > 0) {
                cnts.addProperty(e.getElement().getName(), e.getCount());
            }
        }
        if (cnts.size() > 0) o.add("counters", cnts);

        CardCollectionView imprinted = c.getImprintedCards();
        if (imprinted != null && !imprinted.isEmpty()) {
            JsonArray impArr = new JsonArray();
            for (Card ic : imprinted) {
                impArr.add(ic.getName());
            }
            o.add("imprinted", impArr);
        }
        String chosenType = c.getChosenType();
        if (chosenType != null && !chosenType.isEmpty()) {
            String ct2 = c.getChosenType2();
            o.addProperty("chosen_type", (ct2 != null && !ct2.isEmpty()) ? (chosenType + "/" + ct2) : chosenType);
        }
        List<String> colors = new ArrayList<>();
        if (c.getChosenColors() != null) {
            for (String col : c.getChosenColors()) {
                if (col != null && !col.isEmpty() && !colors.contains(col)) {
                    colors.add(col);
                }
            }
        }
        if (colors.isEmpty() && c.getChosenColor() != null && !c.getChosenColor().isEmpty()) {
            colors.add(c.getChosenColor());
        }
        if (!colors.isEmpty()) {
            o.addProperty("chosen_color", String.join("/", colors));
        }
        if (c.isClassCard()) { // Forge gives every card level 1: until 2026-12-19 each permanent was shown "lvl 1"
            o.addProperty("class_level", c.getClassLevel());
        }
        List<String> named = c.getNamedCards();
        if (named != null && !named.isEmpty()) {
            JsonArray namedArr = new JsonArray();
            for (String nc : named) {
                if (nc != null && !nc.isEmpty()) namedArr.add(nc);
            }
            if (namedArr.size() > 0) o.add("named_cards", namedArr);
        } else if (c.getNamedCard() != null && !c.getNamedCard().isEmpty()) {
            JsonArray namedArr = new JsonArray();
            namedArr.add(c.getNamedCard());
            o.add("named_cards", namedArr);
        }
        return o;
    }


    /** Whether a player may look at a face-down card: one that Forge lets them look at, or one they may play. */
    static boolean mayLook(Card c, Player viewer) {
        return viewer != null && (c.mayPlayerLook(viewer) || !c.mayPlay(viewer).isEmpty()
                || viewer.equals(c.getController()) && (c.isInZone(ZoneType.Battlefield) || c.isInZone(ZoneType.Stack)));
    }

    /** The permanents of each game that all have seen face up where they are, by the turn they came: what is turned face
     *  down later (Ixidron, Backslide) is no secret. Until 2026-12-24 it was " 2/2" to everybody, its controller too. */
    private static final Map<Game, Map<Integer, Integer>> SEEN = Collections.synchronizedMap(new WeakHashMap<>());

    /** To be told of at every decision, whoever makes it. */
    static void watch(Game game) {
        Map<Integer, Integer> before = SEEN.getOrDefault(game, Map.of());
        Map<Integer, Integer> now = new HashMap<>();
        for (Card c : game.getCardsIn(ZoneType.Battlefield)) {
            if (!c.isFaceDown() || Integer.valueOf(c.getTurnInZone()).equals(before.get(c.getId()))) {
                now.put(c.getId(), c.getTurnInZone());
            }
        }
        SEEN.put(game, now);
    }

    /** Whether a viewer knows what a card is. */
    static boolean known(Card c, Player viewer) {
        return !c.isFaceDown() || mayLook(c, viewer) || c.isInZone(ZoneType.Battlefield) && SEEN.getOrDefault(c.getGame(), Map.of()).containsKey(c.getId());
    }

    /** A card's name as the viewer knows it. Forge names a face-down card's state "", so until 2026-12-19 a hideaway or
     *  foretold card the pilot could play was listed and offered with no name. */
    static String knownName(Card c, Player viewer) {
        if (!c.isFaceDown()) {
            return c.getName();
        }
        String name = c.getName(c.getState(CardStateName.Original));
        return known(c, viewer) && name != null && !name.isEmpty() ? name + " (face down)" : "a face-down card";
    }

    public static String clip(String s, int max) {
        if (s == null) return "";
        s = s.replace("\r", "").trim();
        return s.length() <= max ? s : s.substring(0, max - 1) + "…";
    }
}
