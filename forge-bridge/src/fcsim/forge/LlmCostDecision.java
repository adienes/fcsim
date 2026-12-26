package fcsim.forge;

import com.google.gson.JsonObject;
import forge.ai.AiCostDecision;
import forge.game.GameEntityCounterTable;
import forge.game.card.Card;
import forge.game.card.CardCollection;
import forge.game.card.CardCollectionView;
import forge.game.card.CardLists;
import forge.game.card.CardPredicates;
import forge.game.card.CounterType;
import forge.game.cost.*;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;
import forge.game.zone.ZoneType;

import java.util.ArrayList;
import java.util.Collection;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.Callable;
import java.util.function.ToIntFunction;
import java.util.regex.Pattern;

import static fcsim.forge.Labels.sourceName;
import static fcsim.forge.Labels.spellText;

/**
 * The cards this seat pays a cost with (discard, sacrifice, exile, tap or untap creatures, return, put into the
 * library, reveal) are the pilot's, for its own plays and for costs an effect asks it to pay. Mana stays with
 * Forge's AI. Until 2026-12-16 only discard, sacrifice and exile from hand were asked, and only for its own plays.
 */
final class LlmCostDecision extends AiCostDecision {
    /** Until 2026-12-25 any "shares" was taken for one: the card that Dream Halls takes, of the spell's color, was the AI's choice. */
    private static final Pattern ACROSS_CARDS = Pattern.compile(
            "\\+with(Total|Shared|Types|Same|Different)|sharesCreatureTypeWith|^random$", Pattern.CASE_INSENSITIVE);

    private final Questions ask;

    LlmCostDecision(Player p, SpellAbility sa, boolean effect, Questions ask) {
        super(p, sa, effect);
        this.ask = ask;
    }

    private CardCollection fitting(CardCollectionView cards, String type) {
        return CardLists.getValidCards(cards, type.split(";"), player, source, ability);
    }

    /** The pilot's answer on a part of the cost, or null: then it is paid as Forge's AI has it. */
    private <T> T asked(CostPart part, Callable<T> question) {
        return ask.guarded("cost " + part.getClass().getSimpleName(), question);
    }

    /** The cards of the player's own zones that fit the cost's type. */
    private CardCollection own(CostPart part, Iterable<ZoneType> zones) {
        return fitting(player.getCardsIn(zones), part.getType());
    }

    private CardCollection own(CostPart part, ZoneType zone) {
        return own(part, List.of(zone));
    }

    /** The same of everyone's. */
    private CardCollection anyones(CostPart part, Iterable<ZoneType> zones) {
        return fitting(ask.game.getCardsIn(zones), part.getType());
    }

    /**
     * Forge's AI works out how many cards the cost takes and whether it can be paid; the pilot then chooses which,
     * from the cards that fit. A cost with a rule across its cards (total power, shared names or types) stays with
     * the AI, counted.
     */
    private PaymentDecision pilotPays(CostPartWithList part, PaymentDecision ai, CardCollectionView pool, String verb) {
        String type = part.getType();
        if (ai == null && !part.payCostFromSource() && !ACROSS_CARDS.matcher(type).find()) {
            // the AI does not give up what the ability is aimed at, nor tap what it wants to keep: Slobad's last artifact
            // could not be sacrificed to Slobad (2026-12-24), nor the last creature be tapped for Bramblesnap (2026-12-25)
            int needed = part.getAbilityAmount(ability);
            ai = needed > 0 && pool.size() >= needed ? PaymentDecision.card(new CardCollection(pool.subList(0, needed))) : null;
        }
        if (ai == null || ai.cards.isEmpty() || part.payCostFromSource()) {
            return ai;
        }
        int n = ai.cards.size();
        List<Card> cards = new ArrayList<>(pool);
        if (cards.size() <= n || Alike.groups(cards, player).size() == 1) {
            return ai; // all of them, or any alike
        }
        if (ACROSS_CARDS.matcher(type).find() || !cards.containsAll(ai.cards)) {
            ask.seat.fellBack("cost: Forge's AI chooses the cards " + verb + " for " + part + " (" + type + ")");
            return ai;
        }
        List<Card> chosen = asked(part, () -> ask.cards(ability, verb + " " + n + " to pay: " + part, cards, n, n));
        return chosen != null && chosen.size() == n ? PaymentDecision.card(chosen) : ai;
    }

    @Override
    public PaymentDecision visit(CostDiscard part) {
        if ("Hand".equals(part.getType()) || "LastDrawn".equals(part.getType())) {
            return super.visit(part);
        }
        if (part.getType().contains("+WithSameName")) {
            return discardAlike(part);
        }
        return pilotPays(part, super.visit(part), own(part, ZoneType.Hand), "Discard");
    }

    /** "Discard two nonland cards with the same name" (Sphinx of the Chimes), which Forge's AI never pays: the pilot says which name. */
    private PaymentDecision discardAlike(CostDiscard part) {
        int n = part.getAbilityAmount(ability);
        Map<String, List<Card>> named = new LinkedHashMap<>();
        fitting(player.getCardsIn(ZoneType.Hand), part.getType().replace("+WithSameName", ""))
                .forEach(c -> named.computeIfAbsent(c.getName(), k -> new ArrayList<>()).add(c));
        named.values().removeIf(cards -> cards.size() < n);
        if (named.isEmpty()) {
            return null;
        }
        List<Card> one = Alike.firsts(new ArrayList<>(named.values()));
        List<Card> said = one.size() == 1 ? one : asked(part, () ->
                ask.cards(ability, "Discard " + n + " with the same name to pay: say which name", one, 1, 1));
        Card name = (said == null || said.isEmpty() ? one : said).get(0);
        return PaymentDecision.card(new CardCollection(named.get(name.getName()).subList(0, n)));
    }

    @Override
    public PaymentDecision visit(CostExile part) {
        if ("All".equals(part.getType()) || part.getType().contains("FromTop")) {
            return super.visit(part);
        }
        // from the payer's own zones, unless the cost says anyone's: until 2026-12-23 Fury's evoke could exile a red card
        // from an opponent's hand, and Force of Will showed the pilot what blue cards the others held
        CardCollection fit = part.zoneRestriction != 1 ? anyones(part, part.getFrom()) : own(part, part.getFrom());
        return pilotPays(part, super.visit(part), CardLists.filter(fit, CardPredicates.canExiledBy(ability, isEffect())), "Exile");
    }

    @Override
    public PaymentDecision visit(CostSacrifice part) {
        CardCollection can = CardLists.filter(own(part, ZoneType.Battlefield), CardPredicates.canBeSacrificedBy(ability, isEffect()));
        if ("All".equals(part.getAmount())) {
            // the AI never wants to, so Kaervek's Spite and Soulblast were offered and could not be paid for (2026-12-24)
            return PaymentDecision.card(can);
        }
        return pilotPays(part, super.visit(part), can, "Sacrifice");
    }

    @Override
    public PaymentDecision visit(CostEnlist part) {
        return pilotPays(part, super.visit(part), CostEnlist.getCardsForEnlisting(player), "Tap");
    }

    @Override
    public PaymentDecision visit(CostTapType part) {
        return part.getType().contains("+withTotalPowerGE") ? crew(part)
                : pilotPays(part, super.visit(part), tappable(own(part, ZoneType.Battlefield)), "Tap");
    }

    private CardCollection tappable(CardCollection cards) {
        return CardLists.filter(cards, ability.isCrew() ? CardPredicates.CAN_CREW : CardPredicates.CAN_TAP);
    }

    /** Crew, saddle, teamwork: Forge's AI said which creatures until 2026-12-25, and Llanowar Elves crewed before they gave mana. */
    private PaymentDecision crew(CostTapType part) {
        PaymentDecision ai = super.visit(part);
        String[] type = part.getType().split("\\+withTotalPowerGE");
        List<Card> can = tappable(fitting(player.getCardsIn(ZoneType.Battlefield), type[0]));
        int least = Integer.parseInt(type[1]);
        ToIntFunction<Card> power = c -> CardLists.getTotalPower(List.of(c), ability);
        int total = can.stream().mapToInt(power).sum(), smallest = can.stream().mapToInt(power).min().orElse(0);
        boolean allNeeded = total - smallest < least && can.stream().allMatch(c -> power.applyAsInt(c) > 0);
        if (ai == null || ai.cards.isEmpty() || can.size() < 2 || allNeeded) {
            return ai;
        }
        List<Card> chosen = asked(part, () ->
                ask.worth(sourceName(ability), "Tap creatures to pay: " + spellText(ability).split(" \\(")[0], can, least, "power", power));
        return chosen == null ? ai : PaymentDecision.card(chosen);
    }

    @Override
    public PaymentDecision visit(CostUntapType part) {
        return pilotPays(part, super.visit(part), CardLists.filter(anyones(part, List.of(ZoneType.Battlefield)), Card::isTapped), "Untap");
    }

    @Override
    public PaymentDecision visit(CostReturn part) {
        return pilotPays(part, super.visit(part), own(part, ZoneType.Battlefield), "Return");
    }

    @Override
    public PaymentDecision visit(CostPutCardToLib part) {
        List<ZoneType> from = List.of(part.getFrom());
        return pilotPays(part, super.visit(part), part.isSameZone() ? anyones(part, from) : own(part, from), "Put into the library");
    }

    @Override
    public PaymentDecision visit(CostReveal part) {
        if ("Hand".equals(part.getType()) || part.getType().contains("SameColor")) {
            return super.visit(part);
        }
        return pilotPays(part, super.visit(part), own(part, part.getRevealFrom()), "Reveal");
    }

    // Those below were Forge's AI's until 2026-12-24, unasked: Murk Strider took the largest card out of exile.

    @Override
    public PaymentDecision visit(CostBehold part) {
        return pilotPays(part, super.visit(part), own(part, part.getRevealFrom()), "Behold");
    }

    @Override
    public PaymentDecision visit(CostBeholdExile part) {
        return pilotPays(part, super.visit(part), own(part, part.getRevealFrom()), "Behold and exile");
    }

    @Override
    public PaymentDecision visit(CostExiledMoveToGrave part) {
        return pilotPays(part, super.visit(part), anyones(part, List.of(ZoneType.Exile)), "Put into the graveyard");
    }

    @Override
    public PaymentDecision visit(CostExert part) {
        return pilotPays(part, super.visit(part), anyones(part, List.of(ZoneType.Battlefield)), "Exert");
    }

    @Override
    public PaymentDecision visit(CostGainControl part) {
        return pilotPays(part, super.visit(part), CardLists.filter(anyones(part, List.of(ZoneType.Battlefield)), c -> c.canBeControlledBy(player)),
                "Gain control of");
    }

    @Override
    public PaymentDecision visit(CostPutCounter part) {
        if (part.payCostFromSource()) {
            return super.visit(part);
        }
        return pilotPays(part, super.visit(part), CardLists.filter(anyones(part, List.of(ZoneType.Battlefield)),
                CardPredicates.canReceiveCounters(part.getCounter())), "Put the counter on");
    }

    @Override
    public PaymentDecision visit(CostUnattach part) {
        return pilotPays(part, super.visit(part), part.findCardToUnattach(source, player, ability), "Unattach");
    }

    @Override
    public PaymentDecision visit(CostForage part) {
        CardCollection food = CardLists.filter(player.getCardsIn(ZoneType.Battlefield), CardPredicates.isType("Food"),
                CardPredicates.canBeSacrificedBy(ability, isEffect()));
        CardCollection dead = exilableDead();
        boolean eats = !food.isEmpty();
        if (eats && dead.size() >= 3) {
            eats = !Boolean.FALSE.equals(asked(part, () -> ask.one("choose_entity", sourceName(ability), "Forage", null, List.of(true, false),
                    eat -> eat ? "Sacrifice a Food" : "Exile three cards from your graveyard")));
        }
        return eats ? pilotPays(part, PaymentDecision.card(food.get(0)), food, "Sacrifice")
                : dead.size() < 3 ? null : pilotPays(part, PaymentDecision.card(new CardCollection(dead.subList(0, 3))), dead, "Exile");
    }

    private CardCollection exilableDead() {
        return CardLists.filter(player.getCardsIn(ZoneType.Graveyard), CardPredicates.canExiledBy(ability, isEffect()));
    }

    @Override
    public PaymentDecision visit(CostCollectEvidence part) {
        PaymentDecision ai = super.visit(part);
        CardCollection dead = exilableDead();
        if (ai == null || dead.size() == ai.cards.size()) {
            return ai;
        }
        List<Card> chosen = asked(part, () -> ask.worth(sourceName(ability), "Exile cards from your graveyard to pay: " + part, dead,
                part.getAbilityAmount(ability), "mana value", Card::getCMC));
        return chosen == null ? ai : PaymentDecision.card(chosen);
    }

    @Override
    public PaymentDecision visit(CostRemoveCounter part) {
        PaymentDecision ai = super.visit(part);
        if (ai == null || part.payCostFromSource() || part.getType().equals("OriginalHost")) {
            return ai;
        }
        // all of them from one card, as Forge has it
        int n = ai.counterTable.values().stream().mapToInt(Collection::size).sum();
        List<Card> have = CardLists.filter(fitting(player.getCardsIn(part.zone), part.getType()), c -> c.getCounters(part.counter) >= n);
        if (n == 0 || have.size() < 2) {
            return ai;
        }
        List<Card> chosen = asked(part, () ->
                ask.cards(ability, "Choose where to remove " + n + " " + part.counter.getName() + " counter(s) to pay", have, 1, 1));
        if (chosen == null || chosen.isEmpty()) {
            return ai;
        }
        GameEntityCounterTable table = new GameEntityCounterTable();
        table.put(null, chosen.get(0), part.counter, n);
        return PaymentDecision.counters(table);
    }

    private record Counters(Card on, CounterType type) {
        int have() {
            return on.getCounters(type);
        }
    }

    @Override
    public PaymentDecision visit(CostRemoveAnyCounter part) {
        PaymentDecision ai = super.visit(part);
        int n = part.getAbilityAmount(ability);
        List<Counters> all = counters(part);
        int have = all.stream().mapToInt(Counters::have).sum();
        if (n <= 0 || have < n) {
            return ai;
        }
        List<Counters> picked = null;
        if (all.size() > 1 && have > n) {
            picked = asked(part, () -> pickCounters(all, n, "Remove " + n + " counter(s) to pay: " + part));
            if (picked == null && ai != null) {
                return ai;
            }
        }
        GameEntityCounterTable table = new GameEntityCounterTable();
        if (picked != null) {
            picked.forEach(c -> table.put(null, c.on, c.type, 1));
        } else { // no choice, or no answer: the first there are
            int left = n;
            for (Counters c : all) {
                int take = Math.min(left, c.have());
                if (take > 0) {
                    table.put(null, c.on, c.type, take);
                }
                left -= take;
            }
        }
        return PaymentDecision.counters(table);
    }

    /** The kinds of counters the cost may take, on each card. */
    private List<Counters> counters(CostRemoveAnyCounter part) {
        CardCollectionView from = part.payCostFromSource() ? new CardCollection(ability.getHostCard()) : own(part, ZoneType.Battlefield);
        List<Counters> all = new ArrayList<>();
        for (Card c : from) {
            c.getCounters().elementSet().stream().filter(type -> part.counter == null || part.counter.equals(type))
                    .sorted(Comparator.comparing(CounterType::getName)) // the same order every time
                    .forEach(type -> all.add(new Counters(c, type)));
        }
        return all;
    }

    private List<Counters> pickCounters(List<Counters> all, int n, String title) {
        Frame f = new Frame().ask(sourceName(ability), title, spellText(ability), n, n);
        for (Counters c : all) {
            JsonObject o = f.option(c.type.getName() + " counter of " + c.on.getName() + " (it has " + c.have() + ")");
            o.addProperty("id", c.on.getId());
            o.addProperty("copies", c.have());
        }
        f.tellApart(all.stream().map(Counters::on).toList());
        f.facts.addProperty("repeats", true);
        return ask.pick("choose_cards", f, all);
    }
}
