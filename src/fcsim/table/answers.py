"""What a table can be asked about a seat without changing anything: the questions a briefing, a report and a driver put to it.

Whether a land could be played, what the seat's mana is and pays for (one card at a time, together, and in the order
the table itself would pay), how each card it holds stands to being paid for, who could attack, what could block
what, which attacks nothing could block, which effects bear on a kind of event, and what a combat damage step comes
to. Each is the table's own answer, the one a call would meet: `affordable` offers what `cast` would take.

`Answers` is part of `Table` (`table.Table`), which gives it the game, each seat's handles and what it was told of the cards.
"""

from __future__ import annotations

from . import combat, ledger, mana, mechanics, payment, rules, turn
from .model import Game


class Answers:
    def land_play_open(self, seat: int) -> bool:
        """Whether `seat` could play a land now as its land play for the turn, as far as the table can tell (rules 305.1
        and 305.2): it has priority in a main phase of its own turn with the stack empty, and has played no land this
        turn. A land play beyond the first is an effect's to allow and its player's to name; the table then takes it."""
        game = self.game
        return turn.own_main_phase(game, seat) and game.control.kind == "priority" and seat in game.control.seats and game.turn.land_plays < 1

    def affordable(self, seat: int) -> list[dict]:
        """The cards in `seat`'s hand and command zone that it could pay for now, each with a payment ready to use, in
        the seat's own handles: {name, card, tap, pool?, costs?}. Mana is counted from its usable sources and its pool
        (`mana.usable`), and each payment is the one the table would make by itself for that card alone (`mana.plan`): it
        spends first what the other cards held want least. `costs` says what the payment costs beside mana, a sentence
        a source ("Treasure: it is sacrificed"); the table pays those as the payment is made. A card with an additional
        cost ("sacrifice a creature") is left out when the board shows no way of paying it; where it is paid, or the
        table cannot tell, the entry has `also`, the cost in the card's words, and with it `unchecked` true for a card
        that is castable by its mana alone, as far as the table can say. Each payment is for its card alone: two of
        them may tap the same land (`payments_together` gives payments that do not)."""
        if not self.card_lookup:
            return []
        costs, spells = [], {}
        for obj_id, tax in self._held(seat):
            obj = self.game.objects[obj_id]
            card = self.card_lookup(obj.name)
            halves = (card or {}).get("halves", []) if rules.split_spells(self.game) else []
            for face in halves or [card]:
                if halves and "Aftermath" in face["keywords"]:
                    continue
                extra = payment.additional(self.game, seat, obj, face)
                if extra and extra[0] == payment.UNMET:
                    continue
                name = face["name"] if halves else obj.name
                costs.append((name, face, tax))
                spells.setdefault(name, (obj_id, face if halves else None))
        return [self._offer(seat, spells[name][0], used, half=spells[name][1]) for name, used in mana.affordable(self.game, seat, costs, self.card_lookup)]

    def delve_options(self, seat: int) -> dict[int, int]:
        """For each spell brought within reach by delve, its object ID and the fewest cards needed before other cost changes."""
        game = self.game
        available = len(game.seats[seat].graveyard)
        if not (rules.delve_pays(game) and self.card_lookup and available):
            return {}
        offers = {}
        for obj_id, tax in self._held(seat):
            name = game.objects[obj_id].name
            card = self.card_lookup(name)
            if "Delve" not in (card or {}).get("keywords", []):
                continue
            cost = mana.cost_of(card, tax)
            if cost is None:
                continue
            sources = mana.uses(game, seat, self.card_lookup, paying=[card])
            for count in range(min(cost[0], available) + 1):
                if mana.plan([(cost[0] - count, cost[1])], sources) is not None:
                    if count:
                        offers[obj_id] = count
                    break
        return offers

    def _offer(self, seat: int, obj_id: int, used: list[mana.Use], *, half: dict | None = None) -> dict:
        """A card with the payment the table worked out for it, as `affordable` gives it."""
        game, handles, name = self.game, self.handles[seat], self.game.objects[obj_id].name
        floating = "".join(use.floating for use in used if use.floating)
        dear = [f"{game.objects[use.id].name}: {', '.join(mana.price(use.way))}" for use in used if use.way is not None and mana.price(use.way)]
        extra = payment.additional(game, seat, game.objects[obj_id], half or self.card_lookup(name))
        return {"name": name, **({"half": half["name"]} if half else {}), "card": handles.of("c", obj_id), "tap": [handles.of("c", use.id) for use in used if use.id is not None],
                **({"pool": floating} if floating else {}), **({"costs": dear} if dear else {}),
                **({"also": extra[1], **({"unchecked": True} if extra[0] == payment.UNCHECKED else {})} if extra else {})}

    def _held(self, seat: int, game: Game | None = None) -> list[tuple[int, int]]:
        """The cards a seat could cast in the ordinary way, each with its commander tax: its hand and its command zone."""
        game = game or self.game
        me = game.seats[seat]
        return [(i, 0) for i in me.hand] + [(i, 2 * me.commander_casts.get(game.objects[i].name, 0)) for i in me.command]

    def _kept_for(self, seat: int, game: Game, cost: mana.Cost, card: dict | None, but: set[int], spent: frozenset[int] | set[int] = frozenset()) -> list[mana.Cost | None]:
        """What a payment the table chooses for one card is to leave the colors for (`mana.beside`): the costs of the
        other cards its player holds, all but those in `but`, that could be paid for beside it."""
        if not self.card_lookup:
            return []
        return mana.beside(game, seat, cost, card, self._costed([entry for entry in self._held(seat, game) if entry[0] not in but], game), self.card_lookup, spent=spent)

    def _castable(self, seat: int) -> list[tuple[int, int]]:
        """`_held`, without the cards whose additional cost the board shows no way of paying."""
        def unmet(obj_id: int) -> bool:
            extra = payment.additional(self.game, seat, self.game.objects[obj_id], self.card_lookup(self.game.objects[obj_id].name))
            return extra is not None and extra[0] == payment.UNMET
        return [(obj_id, tax) for obj_id, tax in self._held(seat) if not unmet(obj_id)]

    def _costed(self, held: list[tuple[int, int]], game: Game | None = None) -> list[tuple[str, dict | None, int]]:
        game = game or self.game
        return [(game.objects[i].name, self.card_lookup(game.objects[i].name), tax) for i, tax in held]

    def mana_ready(self, seat: int) -> list[dict]:
        """The mana `seat` could spend now, source by source: each permanent with a mana ability it could use now and the
        table could pay for whole (`mana.usable`) as {"colors", "amount", "of_each", "card": its handle}, and each floating
        mana as {"colors", "amount": 1, "of_each", "card": None, "floating": color}. `amount` is what the source nets, less
        the mana its own ability takes (Cabal Coffers with five Swamps is 3), and with `colors` it is what pays for
        anything, which is what `affordable` counts when it is not told what is paid for. `of_each` is how much of
        `amount` could be each of those colors: a land that makes {R}{G} is two mana, one of them red. A source whose mana may be spent only on some things
        also has "restricted": {"amount", "colors", "text"}, the most it gives where its restriction fits and what the
        card says that restriction is; its `amount` is then 0 if none of its mana pays for anything. A source whose mana
        costs more than a tap has "costs", a sentence for each ability that does ("{U}{R}: it deals 1 damage to its
        controller", "{W}{U}{B}{R}{G}: it is sacrificed"); the table pays those when the source is used in a payment."""
        def colors(found) -> list[str]:
            return sorted(found, key=(mana.COLORS + "C").index)

        def most(found: list) -> tuple[int, set[str]]:
            return max([0, *(len(units) - way["mana_in"] for way, units in found)]), {color for _, units in found for unit in units for color in unit}

        def of_each(found: list, amount: int) -> dict[str, int]:
            return {color: min(amount, max(sum(1 for unit in units if color in unit) for _, units in found)) for color in colors(most(found)[1])}
        by_source: dict[int, list] = {}
        for obj, way, units in mana.usable(self.game, seat, self.card_lookup):
            by_source.setdefault(obj.id, []).append((way, units))
        ready = []
        for obj_id, found in by_source.items():
            plain = [(way, units) for way, units in found if not way["restricted"]]
            (amount, free), (limit, any_colors) = most(plain), most(found)
            limited = limit > amount or (any_colors != free and limit > 0)
            dear = ["".join(f"{{{c}}}" for c in colors(way["colors"])) + ": " + ", ".join(mana.price(way)) for way, _ in found if mana.price(way)]
            if amount or limited:
                ready.append({"colors": colors(free) if amount else [], "amount": amount, "of_each": of_each(plain, amount) if amount else {}, "card": self.handles[seat].of("c", obj_id),
                              **({"restricted": {"amount": limit, "colors": colors(any_colors),
                                                 "text": " ".join(dict.fromkeys(way["restriction"] for way, _ in found if way["restricted"]))}} if limited else {}),
                              **({"costs": dear} if dear else {})})
        return ready + [{"colors": [m[0]], "amount": 1, "of_each": {m[0]: 1}, "card": None, "floating": m[0]} for m in self.game.seats[seat].pool]

    def payable_together(self, seat: int, *, among: int = 10) -> list[list[str]]:
        """The largest sets of the cards in `seat`'s hand and command zone that its ready mana pays for together, by
        name, commander tax included: see `mana.payable_together` for what "largest" means and what the search costs.
        Together means a payment for each with no permanent in two of them, and `payments_together` gives those. A card
        whose additional cost the board shows no way of paying is in none (see `affordable`)."""
        if not self.card_lookup:
            return []
        return mana.payable_together(self.game, seat, self._costed(self._castable(seat)), self.card_lookup, among=among)

    def payments_together(self, seat: int, names: list[str]) -> list[dict] | None:
        """Payments that pay for all of these cards of `seat`'s at once, in the order given: an entry each, as `affordable`
        gives one, and no permanent or floating mana in two of them, so that all can be made one after another. None if
        the cards cannot be paid for together, or one of them is not a card the seat could cast (`payable_together`
        gives the sets that can)."""
        if not self.card_lookup:
            return None
        held = self._castable(seat)
        chosen = []
        for name in names:
            found = next((entry for entry in held if self.game.objects[entry[0]].name == name and entry not in chosen), None)
            if found is None:
                return None
            chosen.append(found)
        paid = mana.together(self.game, seat, self._costed(chosen), self.card_lookup, others=self._costed([entry for entry in held if entry not in chosen]))
        return None if paid is None else [self._offer(seat, obj_id, used) for (obj_id, _), used in zip(chosen, paid, strict=True)]

    def payments_in_turn(self, seat: int, names: list[str]) -> list[dict] | None:
        """The payments the table would choose by itself (`"payment": "auto"`) for these cards of `seat`'s, cast one after
        another in the order given: an entry each, as `affordable` gives one. None where the table's own choice for one
        card leaves a later one unpaid, or one of them is not a card the seat could cast: cards that `payable_together`
        lists are then paid for only by payments chosen together (`payments_together`). Each choice is made as the cast
        would make it, on the mana as it stands now: what a spell does once it has resolved is not foreseen."""
        if not self.card_lookup:
            return None
        held, cast, spent, offers = self._castable(seat), [], set(), []
        for name in names:
            found = next((entry for entry in held if self.game.objects[entry[0]].name == name and entry not in cast), None)
            card = self.card_lookup(name)
            cost = mana.cost_of(card, found[1]) if found is not None else None
            if cost is None:
                return None
            cast.append(found)
            used = payment.choice(self.game, seat, cost, card, self.card_lookup, self._kept_for(seat, self.game, cost, card, {i for i, _ in cast}, spent), spent=spent)
            if used is None:
                return None
            spent |= {use.slot for use in used}
            offers.append(self._offer(seat, found[0], used))
        return offers

    def payability(self, seat: int) -> list[dict]:
        """How each card `seat` could cast in the ordinary way stands to being paid for now: every card in its hand and
        its command zone with a mana cost (a land and a card that can only be suspended have none, `mana.cost_of`), as
        {"name", "card": its handle, "can", "needs": the mana its cost takes, commander tax included and X at 1}.
        `can` is one of `PAYABILITY`, the best first:

            payable      the table would take a payment for it now (`affordable` or `delve_options` offers it)
            mana_alone   its mana is there, and it has an additional cost the table cannot check
            extra_cost   its mana is there, and the board shows no way of paying its additional cost
            colours      there is as much mana as its cost has symbols, and not in the colours
            short        too little mana

        A card the table was told nothing of is left out."""
        if not self.card_lookup:
            return []
        game, found, ready = self.game, [], mana.usable(self.game, seat, self.card_lookup)
        delve = self.delve_options(seat)
        for obj_id, tax in self._held(seat):
            obj = game.objects[obj_id]
            card = self.card_lookup(obj.name)
            cost = mana.cost_of(card, tax)
            reach = "payable" if obj_id in delve else mana.reach(game, seat, cost, card, self.card_lookup, ready=ready)
            if reach is None:
                continue
            extra = payment.additional(game, seat, obj, card)
            can = reach if reach != "payable" or extra is None or extra[0] == payment.MET else "mana_alone" if extra[0] == payment.UNCHECKED else "extra_cost"
            found.append({"name": obj.name, "card": self.handles[seat].of("c", obj_id), "can": can, "needs": cost[0] + len(cost[1]) - delve.get(obj_id, 0),
                          **({"delve": delve[obj_id]} if obj_id in delve else {})})
        return found

    def attackers(self, seat: int) -> list[dict]:
        """The creatures `seat` could declare as attackers as the table stands, as far as it can tell
        (`mechanics.attack_problem`: untapped, no defender, there since its turn began or with haste), each as {"id",
        "card": its handle for `seat`, "name", "power": its power now, or None where the table does not know it}."""
        game, lookup = self.game, self.card_lookup
        return [{"id": obj.id, "card": self.handles[seat].of("c", obj.id), "name": obj.name, "power": (mechanics.stats(game, obj, lookup) or {}).get("power")}
                for obj in mechanics.creatures(game, seat) if mechanics.attack_problem(game, obj, lookup) is None]

    def could_block(self, blocker: int, attacker: int) -> bool:
        """Whether the table would let one permanent block another now, both by internal id (`mechanics.block_problem`):
        what the numbers and keywords say, and what the card data says flatly of either ("can't block", "can't be blocked")."""
        return mechanics.block_problem(self.game, self.game.objects[blocker], self.game.objects[attacker], self.card_lookup) is None

    def open_attacks(self, seat: int) -> list[dict]:
        """The attacks of `seat`'s that nothing untapped could block (`mechanics.open_attacks` says exactly what that
        means and what it leaves out), each as {"id", "card": its handle for `seat`, "name", "power", "at": the seats of
        the opponents it is open at}. A fact about the board, and no advice: whether to attack is its player's to judge."""
        return [{"id": obj.id, "card": self.handles[seat].of("c", obj.id), "name": obj.name, "power": power, "at": at}
                for obj, power, at in mechanics.open_attacks(self.game, seat, self.card_lookup)]

    def bearing(self, kind: str) -> list[dict]:
        """The effects in play that the table cannot apply itself and that speak of events of this kind (a key of
        `ledger.CONCERNS`: draw, mill, life, counters, token, damage, untap, loss, combat, death, unspent_mana, sacrifice), each as
        {source, controller, text}. While the list is not empty the table does not perform such an event by itself,
        and a driver should not have it do so either: `not table.bearing("combat")` is what a driver asks before it
        applies the table's combat arithmetic unasked. For combat the list also has what the card data shows a card in
        play to say of combat damage that the table does not apply (`mechanics.said`): protection, a creature in this
        combat with "prevent all combat damage that would be dealt to this creature", a permanent with "each creature
        assigns combat damage equal to its toughness"."""
        found = [{"source": ledger.named(self.game, e), "controller": e.get("controller"), "text": str(e.get("text", ""))} for e in ledger.bearing(self.game, kind)]
        if kind == "combat" and self.card_lookup:
            fighting = [i for entry in (*self.game.turn.attackers, *self.game.turn.blockers) for i in (entry["attacker"], entry.get("blocker"))]
            found += [{"source": source.name, "controller": source.controller, "text": text}
                      for source, text in mechanics.said(self.game, self.card_lookup, "damage", [i for i in fighting if i is not None])]
        return found

    def proposed_damage(self, viewer: int | None) -> dict | None:
        """This combat damage step as the table works it out, in `viewer`'s handles, with a line of
        text for each thing that would happen. None when it cannot, or no damage step is waiting."""
        return combat.proposed(self.game, self.handles[viewer], self.card_lookup)
