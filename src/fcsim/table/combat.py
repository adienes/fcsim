"""The three calls of combat: declaring attackers, declaring blockers, dealing combat damage.

What may attack and block and what the damage comes to is worked out in `mechanics`, from numbers; this module is
what a seat's call then does to the game. A declaration the table can see is illegal is refused unless its player
names the effect that allows it (`because`); damage is dealt as the table worked it out (`as_proposed`) or as the
player assigns it, and what follows from the table's own numbers (lifelink, deaths, a second damage step) is done
with it.
"""

from __future__ import annotations

from . import ledger, mechanics, mutations, ops, rules, triggers, turn
from .model import Attack, Block, Dice, Game, Obj, TableError, refuse
from .told import Lookup
from .views import Handles


def _expect(game: Game, action: str) -> None:
    if game.control.action != action:
        raise TableError("wrong_action", f"The table is waiting for `{game.control.action}`.")


def declare_attackers(game: Game, seat: int, args: dict, *, lookup: Lookup | None, replaying: bool) -> tuple[ops.Told, list[str]]:
    _expect(game, "declare_attackers")
    lints, names = [], []
    for attack in args.get("attacks", []):
        attacker = mutations.controlled(game, seat, attack["attacker"], "attack")
        problem = mechanics.attack_problem(game, attacker, lookup)
        if problem and lookup and not args.get("because"):
            refuse(replaying, "say_why", f"{problem} If an effect lets it attack all the same, declare the attack again with `because` "
                                         "naming that effect; nothing has been declared.")
        if attacker.entered_turn == game.turn.number:
            lints.append(f"{ops.public_name(attacker)} came under your control this turn; it needs haste to attack.")
        if attack.get("tap", True):
            attacker.tapped = True
        game.turn.attackers.append(Attack(attacker=attacker.id, target=attack["target"]))
        triggers.saw(game, "attacks", name=attacker.name, controller=seat, obj=attacker)
        names.append(f"{ops.public_name(attacker)}{ops.targets_text(game, [attack['target']]).replace(' targeting', ' at')}")
    lints += _unchecked(game, lookup, "attack", [a["attacker"] for a in game.turn.attackers], "attack")
    turn.turn_action_done(game)
    return ops.Told(public=[f"{game.seats[seat].name} attacks with {', '.join(names) or 'nothing'}."]), lints


def _unchecked(game: Game, lookup: Lookup | None, on: str, fighting: list[int], what: str) -> list[str]:
    """What the creatures declared say of attacking or of blocking that the table cannot check (fear, shadow, protection,
    "can't attack unless ..."), each as a warning that names the card: for the player, and for the auditor after."""
    found = mechanics.said(game, lookup, on, fighting, of_others=False) if lookup else []
    return list(dict.fromkeys(f"{source.name} says \"{text}\", which the table does not check: the {what} stands only if that allows it." for source, text in found))


def declare_blockers(game: Game, seat: int, args: dict, *, lookup: Lookup | None, replaying: bool) -> tuple[ops.Told, list[str]]:
    _expect(game, "declare_blockers")
    attacking, names = {a["attacker"] for a in game.turn.attackers}, []
    for block in args.get("blocks", []):
        blocker = mutations.controlled(game, seat, block["blocker"], "block")
        if block["attacker"] not in attacking:
            raise TableError("not_attacking", "You can only block a creature that is attacking.")
        aimed = next(a["target"] for a in game.turn.attackers if a["attacker"] == block["attacker"])
        if seat not in (aimed.get("seat"), turn.controller_of(game, aimed)) and not args.get("because"):
            attacked = game.objects.get(aimed.get("obj", -1))   # a planeswalker that has since left is still what was attacked
            whom = game.seats[aimed["seat"]].name if "seat" in aimed else \
                f"{ops.public_name(attacked)} ({game.seats[attacked.controller].name})" if attacked else "a permanent that has left"
            refuse(replaying, "say_why", f"{ops.public_name(mutations.get(game, block['attacker']))} is attacking {whom}, "
                                         "not you or a permanent of yours, and only the player attacked blocks it. If an effect lets you block "
                                         "it all the same, declare your blocks again with `because` naming that effect; nothing has been declared.")
        problem = mechanics.block_problem(game, blocker, mutations.get(game, block["attacker"]), lookup)
        if problem and lookup and not args.get("because"):
            refuse(replaying, "say_why", f"{problem} If an effect allows this block all the same, declare your blocks again with "
                                         "`because` naming that effect; nothing has been declared.")
        game.turn.blockers.append(Block(blocker=blocker.id, attacker=block["attacker"]))
        triggers.saw(game, "blocks", name=blocker.name, controller=seat, obj=blocker)
        names.append(f"{ops.public_name(blocker)} blocks {ops.public_name(mutations.get(game, block['attacker']))}")
    problem = mechanics.menace_problem(game, args.get("blocks", []), lookup) if lookup else None
    if problem and not args.get("because"):
        refuse(replaying, "say_why", f"{problem} Declare your blocks again with two blockers on it or none; or with `because`, if an "
                                     "effect allows this block. Nothing has been declared.")
    lints = _unchecked(game, lookup, "block", [i for block in args.get("blocks", []) for i in (block["blocker"], block["attacker"])], "block")
    turn.turn_action_done(game)
    return ops.Told(public=[f"{game.seats[seat].name}: {', '.join(names) or 'no blocks'}."]), lints


def damage(game: Game, dice: Dice, seat: int, args: dict, *, lookup: Lookup | None, replaying: bool) -> ops.Told:
    """One combat damage step: the damage as the table worked it out or as the player assigns it, what follows
    from the table's own numbers (lifelink, deaths), the player's follow-up, and the end of the step."""
    _expect(game, "combat_damage")
    if "assignments" not in args and not args.get("as_proposed") and mechanics.fights(game):
        # A call with neither was taken to deal no damage and to end the step, with attackers standing.
        refuse(replaying, "no_damage", "Attackers stand, and this call does not say what damage is dealt. Send `as_proposed`: true to deal what the table worked "
                                       "out, or `assignments`: who deals how much to whom (an empty list if no damage at all is dealt). Nothing was done.")
    told = ops.Told()
    proposal = _take_proposal(game, args, told, lookup) if args.get("as_proposed") else None
    game.turn.damage_steps += 1
    if rules.strikers_remembered(game) and game.turn.damage_steps == 1:
        game.turn.struck_first = proposal["strikers"] if proposal else \
            sorted({hit["source"] for hit in args.get("assignments", [])}) if args.get("another_step") else []
    fought = {"kind": "combat", "attackers": [game.objects[entry["attacker"]].name for entry in game.turn.attackers if entry["attacker"] in game.objects]}
    with triggers.doing(game, fought):
        spent: dict[int, Obj] = {}  # planeswalkers this step's damage leaves without loyalty: they go once all of it is dealt
        for hit in args.get("assignments", []):
            source = mutations.get(game, hit["source"])
            with triggers.doing(game, {**fought, "source": source.name, "controller": source.controller, "commander": source.is_commander}):
                _deal(game, dice, seat, source, hit["target"], ops.amount_of(hit, "amount"), told, lookup, spent)
        for walker in spent.values():
            _bury_walker(game, walker, told)
        if proposal:
            _after_proposed(game, proposal, told, lookup)
        if args.get("then"):
            followup = ops.apply_batch(game, dice, seat, args["then"], replaying=replaying)
            told.public += followup.public
            told.show += followup.show
    if args.get("another_step"):
        game.turn.remaining.insert(0, "combat_damage")
    if game.control.kind == "turn_action":  # unless a follow-up ended the game or asked a question
        turn.turn_action_done(game)
    elif game.control.kind == "request" and rules.question_ends_damage(game):
        # The damage is dealt. The pen used to come back here once the question was answered, to a step that could be
        # neither finished nor dealt again; now the step ends with the answer, and the attacker acts on it with priority.
        game.requests[-1]["return_to"]["detail"]["done"] = True
    return told


def _take_proposal(game: Game, args: dict, told: ops.Told, lookup: Lookup | None) -> dict:
    """The table's own arithmetic for this step, written into the recorded call so that the journal says what was
    dealt without a reader redoing the sums."""
    proposal = mechanics.propose_damage(game, lookup)
    if proposal is None:
        lacking = mechanics.unknown(game, lookup)
        raise TableError("no_proposal", "The table cannot work this combat out: it lacks the numbers of "
                         f"{', '.join(ops.public_name(o) for o in lacking)}. Give the assignments yourself." if lacking else
                         "This combat's damage has been dealt already, so the table has nothing to propose. If more is to be dealt, "
                         "give the assignments yourself; if not, call combat_damage with `assignments`: [] to end the step.")
    told.public.append("Combat damage as the table worked it out from " + " and ".join(proposal["basis"])
                       + (f" (changed as it is dealt: {'; '.join(proposal['changed'])})" if proposal["changed"] else "") + ":")
    args.update(assignments=proposal["assignments"], another_step=False, deaths=proposal["deaths"])
    return proposal


def _bury_walker(game: Game, walker: Obj, told: ops.Told) -> None:
    with triggers.doing(game, {"kind": "state_based", "rule": "704.5i"}):
        mutations.move(game, walker, "graveyard")
    told.public.append(f"{ops.public_name(walker)} has no loyalty left and is put into its owner's graveyard (rule 704.5i).")


def _deal(game: Game, dice: Dice, seat: int, source: Obj, target: dict, amount: int, told: ops.Told, lookup: Lookup | None, spent: dict[int, Obj]) -> None:
    """Combat damage from one source to one player or permanent, and what the table does about it at once. Damage from
    a source with infect is poison counters on a player and -1/-1 counters on a creature (rule 702.90), and toxic gives a
    player its poison counters besides (702.164c): the card data says which creatures have them (`mechanics.facts`).
    A planeswalker left without loyalty is put in `spent` and stays until the whole step's damage is dealt (rule 510.2):
    removed at once, it was "gone" to the next attacker's damage, and a combat with more damage than loyalty could not be dealt."""
    def dealt(**to) -> None:
        if amount:
            triggers.saw(game, "damage", name=source.name, controller=source.controller, obj=source, amount=amount, combat=True, **to)

    def as_the_ledger_has_it(would: dict, amount: int) -> ledger.Adjusted:
        changed = ledger.adjusted(game, would) if rules.modifiers_apply(game) else ledger.Adjusted(amount)
        return ledger.Adjusted(amount) if changed.unsure else changed
    poisons = mechanics.facts(game, source, lookup) if rules.poison_dealt(game) and lookup and amount else None
    infect, toxic = bool(poisons and poisons["as_counters"]), poisons["toxic"] if poisons else 0
    if "seat" in target:
        player = game.seats[ops.seat_number(game, target["seat"])]
        lost = ledger.Adjusted(0) if infect else as_the_ledger_has_it(ledger.would(game, "life", seat=player.index, amount=amount, delta=-amount), amount)
        poison = (amount if infect else 0) + toxic
        poison = as_the_ledger_has_it(ledger.would(game, "counters", seat=player.index, amount=poison, kind="poison", delta=poison), poison).amount if poison else 0
        player.life -= lost.amount
        told.public.append(f"{ops.public_name(source)} deals {amount} to {player.name}" + (f" as {poison} poison counter(s) (infect: {player.name} has "
                                                                                           f"{player.counters.get('poison', 0) + poison})." if infect else
                                                                                           f" ({player.life} life" + (f": they lose {lost.amount}, which is {lost.why}" if lost.why else "") + ")"
                                                                                           + (f", and gives {poison} poison counter(s) (toxic: {player.name} has "
                                                                                              f"{player.counters.get('poison', 0) + poison})." if poison else ".")))
        dealt(to="player", to_player=player.index)
        if lost.amount:
            triggers.saw(game, "life", name=player.name, controller=player.index, delta=-lost.amount)
        if poison:
            player.counters["poison"] = player.counters.get("poison", 0) + poison
            triggers.saw(game, "counters", name=player.name, controller=player.index, kind="poison", delta=poison)
        if source.is_commander and amount:
            ops.apply_op(game, dice, seat, {"op": "commander_damage", "seat": player.index, "commander": source.id, "amount": amount}, told)
        return
    victim = mutations.get(game, target["obj"])
    if "planeswalker" in victim.type_line.lower() and "creature" not in victim.type_line.lower():
        # Rule 306.8: damage dealt to a planeswalker takes that many loyalty counters off it; with none left it goes (704.5i).
        left = max(0, victim.counters.get("loyalty", 0) - amount)
        victim.counters["loyalty"] = left
        told.public.append(f"{ops.public_name(source)} deals {amount} to {ops.public_name(victim)}, which has {left} loyalty left.")
        dealt(to="permanent", target_id=victim.id)
        if left == 0 and rules.loyalty_death(game):
            if rules.damage_dealt_together(game):
                spent[victim.id] = victim
            else:
                _bury_walker(game, victim, told)
        return
    dealt(to="permanent", target_id=victim.id)
    if infect and ("creature" in victim.type_line.lower() or victim.face_down):
        victim.counters["-1/-1"] = victim.counters.get("-1/-1", 0) + amount
        triggers.saw(game, "counters", name=ops.public_name(victim), controller=victim.controller, obj=victim, kind="-1/-1", delta=amount)
        told.public.append(f"{ops.public_name(source)} deals {amount} to {ops.public_name(victim)} as {amount} -1/-1 counter(s) (infect).")
        return
    victim.damage += amount
    told.public.append(f"{ops.public_name(source)} deals {amount} to {ops.public_name(victim)}.")


def _after_proposed(game: Game, proposal: dict, told: ops.Told, lookup: Lookup | None) -> None:
    """What follows from damage the table worked out itself: lifelink, the deaths it is sure of, and whether
    anyone is left to deal regular damage after a first-strike step."""
    for who, amount in proposal["gains"].items():
        game.seats[who].life += amount
        triggers.saw(game, "life", name=game.seats[who].name, controller=who, delta=amount)
        told.public.append(f"{game.seats[who].name} gains {amount} life (lifelink) and is at {game.seats[who].life}.")
    for obj_id in proposal["deaths"]:
        dead = game.objects[obj_id]
        gone = mutations.move(game, dead, "graveyard")
        told.public.append(f"{ops.public_name(dead)} has lethal damage and dies.")
        if gone is not None and gone.is_commander:  # it did die; its owner may choose the graveyard instead, by hand
            mutations.move(game, gone, "command")
            told.public.append(f"{gone.name} is a commander, and goes from the graveyard to the command zone (rule 903.9a).")
    later = mechanics.propose_damage(game, lookup) if proposal["first_strike_step"] else None
    if later and later["assignments"]:  # somebody is left to deal regular damage after the first-strike step
        game.turn.remaining.insert(0, "combat_damage")


def proposed(game: Game, handles: Handles, lookup: Lookup | None) -> dict | None:
    """This combat damage step as the table works it out, in one viewer's handles, with a line of
    text for each thing that would happen. None when it cannot, or no damage step is waiting."""
    if game.control.action != "combat_damage":
        return None
    proposal = mechanics.propose_damage(game, lookup)
    if proposal is None:
        return None

    def name(target: dict) -> str:
        return game.seats[target["seat"]].name if "seat" in target else ops.public_name(game.objects[target["obj"]])
    def also(a: dict) -> str:
        return (" as poison counters" if "seat" in a["target"] else " as -1/-1 counters") if a.get("infect") else \
            f" and gives {a['poison']} poison counter(s)" if a.get("poison") else ""
    lines = [f"{ops.public_name(game.objects[a['source']])} deals {a['amount']} to {name(a['target'])}{also(a)}" for a in proposal["assignments"]]
    lines += [f"{game.seats[who].name} gains {amount} (lifelink)" for who, amount in proposal["gains"].items()]
    lines += [f"{ops.public_name(game.objects[i])} dies" for i in proposal["deaths"]]
    return {"lines": lines or ["no damage is dealt"], "first_strike_step": proposal["first_strike_step"], "basis": proposal["basis"],
            "changed": proposal["changed"], "unsure": proposal["unsure"],
            "needs_your_choice": [handles.of("c", i) for i in proposal["needs_choice"]]}
