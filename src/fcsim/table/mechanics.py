"""The arithmetic of combat, which depends on no card's text once the numbers are known.

The table knows no card text, but it is told each card's printed power, toughness and keywords,
it counts +1/+1 and -1/-1 counters itself, and the auditor stamps creatures with their current
values when other cards change them. From those it can work out who deals what to whom, who dies
and who gains life. It offers that as a proposal: the attacking player accepts it, or deals the
damage by hand when a card changes how combat works (prevention, protection, "assigns damage equal
to its toughness"), which the table cannot see. No model does sums it does not have to.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from . import ledger, rules, told
from .model import Game, Obj
from .told import Lookup

KEYWORDS = ("flying", "reach", "first strike", "double strike", "deathtouch", "trample", "lifelink", "vigilance",
            "menace", "haste", "defender", "indestructible")


def _number(value) -> int | None:
    try:
        return int(str(value).strip())
    except ValueError:
        return None


def grown(obj: Obj) -> int:
    """What the +1/+1 and -1/-1 counters on it add to its power and to its toughness."""
    return obj.counters.get("+1/+1", 0) - obj.counters.get("-1/-1", 0)


def stamp(obj: Obj) -> dict | None:
    """The auditor's stamp as it reads now: its numbers, moved by the counters put on or taken off since it was made.
    A stamp counted everything on the day; it was then read alone, and a 2/2 given three +1/+1 counters afterwards was
    still a 2/2 to the table, which destroyed it for 2 damage."""
    made = obj.computed
    if not made or "counted" not in made:
        return made
    now, since = {k: v for k, v in made.items() if k != "counted"}, grown(obj) - made["counted"]
    power, toughness = _number(made.get("power")), _number(made.get("toughness"))
    if since and power is not None and toughness is not None:
        now |= {"power": str(power + since), "toughness": str(toughness + since), "because": f"{made.get('because', '')}; {since:+d}/{since:+d} from counters since"}
    return now


def stats(game: Game, obj: Obj, lookup: Callable[[str], dict | None] | None) -> dict | None:
    """A creature's current power, toughness and combat keywords as far as the table can tell, or
    None when it cannot (a printed "*", a card it was told nothing about). The auditor's stamp, which
    counted everything when it was made, wins over the printed numbers plus counters."""
    printed = told.known(obj, lookup)
    keywords = told.keywords(printed, KEYWORDS)
    stamped = stamp(obj) or {}
    if stamped:
        power, toughness = _number(stamped.get("power")), _number(stamped.get("toughness"))
        keywords = {str(k).lower() for k in stamped["keywords"]} if isinstance(stamped.get("keywords"), list) else keywords
    else:
        power, toughness = _number(printed.get("power")), _number(printed.get("toughness"))
        if power is not None and toughness is not None:
            power, toughness = power + grown(obj), toughness + grown(obj)
    if power is None or toughness is None:
        return None
    return {"power": max(power, 0), "toughness": toughness, "keywords": keywords & set(KEYWORDS),
            "basis": f"the auditor's numbers as of {stamped['as_of']}" if stamped else "printed values and counters"}


_FLAT = ("cant_block", "unblockable", "as_counters", "haste")


def _attached(game: Game, obj: Obj) -> list[Obj]:
    return [other for other in (game.objects[i] for i in game.battlefield) if other.attached_to == obj.id and not other.phased_out and not other.face_down]


def facts(game: Game, obj: Obj, lookup: Lookup | None) -> dict:
    """What the card data says of this permanent in combat beyond its keywords (`cards.model.combat_facts`): what its
    own text says of it, and what the text of whatever is attached to it says of "enchanted creature" or "equipped
    creature". Each of `cant_block`, `unblockable`, `as_counters` (infect) and `haste` (which only what is attached to it
    gives here: its own is a keyword) is the name of the permanent that says so, or None; `toxic` is a number; `says` is
    what else is said of it that the table cannot apply, each as (the permanent that says it, {"text", "on"})."""
    found: dict = {**dict.fromkeys(_FLAT), "toxic": 0, "says": []}
    for source, said in [(obj, told.known(obj, lookup).get("combat")), *((other, (told.known(other, lookup).get("combat") or {}).get("host")) for other in _attached(game, obj))]:
        for fact in _FLAT if said else ():
            found[fact] = found[fact] or (source.name if said[fact] else None)
        found["toxic"] += said["toxic"] if said else 0
        found["says"] += [(source, saying) for saying in said["says"]] if said else []
    return found


def said(game: Game, lookup: Lookup | None, on: str, fighting, *, of_others: bool = True) -> list[tuple[Obj, str]]:
    """What the cards in play say of combat that the table cannot apply and that bears on `on` ("block", "attack" or
    "damage"), each as (the permanent, its words). What a permanent says of itself, or of the permanent it is attached
    to, counts for the creatures in `fighting`; what it says of anything else counts for as long as it is in play,
    and is left out without `of_others`."""
    found = [(source, saying["text"]) for i in dict.fromkeys(fighting) if i in game.objects for source, saying in facts(game, game.objects[i], lookup)["says"] if on in saying["on"]]
    for obj in (game.objects[i] for i in game.battlefield) if of_others else ():
        if not obj.phased_out and not obj.face_down:
            found += [(obj, saying["text"]) for saying in (told.known(obj, lookup).get("combat") or {}).get("others", []) if on in saying["on"]]
    return found


def propose_damage(game: Game, lookup: Callable[[str], dict | None] | None) -> dict | None:
    """This combat damage step as the numbers give it, or None if any creature in combat has numbers
    the table does not know. Ids are internal; `needs_choice` lists attackers with several blockers,
    whose division of damage is their controller's to make (the default kills blockers in the order
    they were declared). An assignment from a creature with infect or toxic says so: `infect`, for damage
    that is poison counters on a player and -1/-1 counters on a creature, and `poison`, the counters a player gets. `unsure` is every reason the table has not to trust these sums: an effect on the
    ledger it cannot apply, and what a card in this combat or in play says of combat damage."""
    turn, fighting = game.turn, fights(game)
    known = {obj_id: stats(game, game.objects[obj_id], lookup) for obj_id in _in_combat(fighting)}
    if None in known.values():
        return None
    quick = {i for i, s in known.items() if s["keywords"] & {"first strike", "double strike"}}
    first_step = bool(quick) and turn.damage_steps == 0
    # Who struck first is remembered, not worked out again from who is left: a first striker that killed its blocker and then
    # died or left took the regular damage step with it, and an unblocked attacker beside it dealt nothing (rule 510.4).
    struck = set(turn.struck_first) if rules.strikers_remembered(game) else quick
    if turn.damage_steps > (1 if struck else 0):
        return None  # this combat's damage has been dealt

    def deals(obj_id: int) -> bool:
        if first_step:
            return obj_id in quick
        return obj_id not in struck or "double strike" in known[obj_id]["keywords"]

    assignments, new_damage, touched, gains, needs_choice, withered = [], {}, set(), {}, [], set()
    changed, unsure = [], [ledger.said(game, e) for e in ledger.bearing(game, "combat")] if rules.modifiers_apply(game) else []
    unsure += [reason for reason in (f'{source.name} says "{text}"' for source, text in said(game, lookup, "damage", known)) if reason not in unsure]
    poisons = {obj_id: facts(game, game.objects[obj_id], lookup) for obj_id in known} if rules.poison_dealt(game) else {}

    def as_the_ledger_has_it(concern: str, amount: int, /, **about) -> int:
        """An amount of damage, life or counters the table would deal or give by itself, as the replacement effects make it."""
        if not rules.modifiers_apply(game) or amount <= 0:
            return amount
        result = ledger.adjusted(game, ledger.would(game, concern, amount=amount, **about))
        if result.unsure:
            unsure.extend(reason for reason in result.unsure.split("; ") if reason not in unsure)
            return amount
        changed.extend([f"{about['obj'].name if about.get('obj') else game.seats[about['seat']].name}: {result.why}"] if result.why else [])
        return result.amount

    def hit(source: int, target: dict, amount: int) -> None:
        # Damage is assigned as the numbers give it and changed as it is dealt (rule 510.1): what is lethal to a blocker
        # is reckoned before any doubling or prevention.
        dealer = game.objects[source]
        amount = as_the_ledger_has_it("damage", amount, seat=dealer.controller, obj=dealer, combat=True, to="player" if "seat" in target else "permanent",
                                      to_player=target.get("seat"), target_id=target.get("obj"))
        if amount <= 0:
            return
        infect, toxic = bool(poisons and poisons[source]["as_counters"]), poisons[source]["toxic"] if poisons else 0
        # Rules 702.90 and 702.164c: infect's damage is poison counters on a player and -1/-1 counters on a creature, and toxic adds its counters.
        poison = as_the_ledger_has_it("counters", (amount if infect else 0) + toxic, seat=target["seat"], kind="poison", delta=(amount if infect else 0) + toxic) \
            if "seat" in target else 0
        withers = infect and target.get("obj") in known
        assignments.append({"source": source, "target": target, "amount": amount, **({"infect": True} if infect else {}), **({"poison": poison} if poison else {})})
        if "obj" in target:
            new_damage[target["obj"]] = new_damage.get(target["obj"], 0) + (0 if withers else amount)
            withered.update({target["obj"]} if withers else set())
            touched.update({target["obj"]} if "deathtouch" in known[source]["keywords"] else set())
        if "lifelink" in known[source]["keywords"]:
            controller = game.objects[source].controller
            gains[controller] = gains.get(controller, 0) + amount

    for attacker, fight in fighting.items():
        mine = known[attacker]
        if deals(attacker):
            left = mine["power"]
            if not fight["blocked"]:
                hit(attacker, fight["target"], left)
            else:
                if len(fight["blockers"]) > 1:
                    needs_choice.append(attacker)
                for index, blocker in enumerate(fight["blockers"]):
                    lethal = 1 if "deathtouch" in mine["keywords"] else max(0, known[blocker]["toughness"] - game.objects[blocker].damage)
                    last = index == len(fight["blockers"]) - 1
                    share = min(left, lethal) if "trample" in mine["keywords"] or not last else left
                    hit(attacker, {"obj": blocker}, share)
                    left -= share
                if "trample" in mine["keywords"]:
                    hit(attacker, fight["target"], left)
        for blocker in fight["blockers"]:
            if deals(blocker):
                hit(blocker, {"obj": attacker}, known[blocker]["power"])
    # A creature that got -1/-1 counters has a toughness these numbers are not: whether it dies is seen once the counters are on
    # it, by the state-based actions. Deathtouch destroys it all the same.
    deaths = [obj_id for obj_id, amount in new_damage.items()
              if obj_id in known and "indestructible" not in known[obj_id]["keywords"]  # a planeswalker or battle attacked is not a creature in combat
              and (obj_id in touched or (obj_id not in withered and game.objects[obj_id].damage + amount >= known[obj_id]["toughness"]))]
    gains = {who: as_the_ledger_has_it("life", amount, seat=who, delta=amount) for who, amount in gains.items()}
    return {"assignments": assignments, "deaths": deaths, "gains": gains, "another_step": first_step, "needs_choice": needs_choice,
            "first_strike_step": first_step, "strikers": sorted(quick) if first_step else [],
            "basis": sorted({s["basis"] for s in known.values()}), "changed": changed, "unsure": unsure}


def fights(game: Game) -> dict[int, dict]:
    """Each attacker still on the battlefield, with what it attacks and the blockers still facing it."""
    fighting: dict[int, dict] = {}
    for entry in game.turn.attackers:
        if entry["attacker"] in game.objects and game.objects[entry["attacker"]].zone == "battlefield":
            fighting[entry["attacker"]] = {"target": entry["target"], "blockers": [], "blocked": False}
    for entry in game.turn.blockers:
        if entry["attacker"] in fighting:
            fighting[entry["attacker"]]["blocked"] = True
            if entry["blocker"] in game.objects and game.objects[entry["blocker"]].zone == "battlefield":
                fighting[entry["attacker"]]["blockers"].append(entry["blocker"])
    return fighting


def _in_combat(fighting: dict[int, dict]) -> list[int]:
    return [*fighting, *(b for f in fighting.values() for b in f["blockers"])]


def unknown(game: Game, lookup: Callable[[str], dict | None] | None) -> list[Obj]:
    """The creatures in this combat whose numbers the table lacks."""
    return [game.objects[i] for i in _in_combat(fights(game)) if stats(game, game.objects[i], lookup) is None]


def menace_problem(game: Game, blocks: list[dict], lookup) -> str | None:
    """An attacker with menace that these blocks leave with exactly one blocker."""
    for attacker_id in {b["attacker"] for b in blocks}:
        attacker = game.objects.get(attacker_id)
        known = stats(game, attacker, lookup) if attacker is not None else None
        if known and "menace" in known["keywords"] and sum(1 for b in blocks if b["attacker"] == attacker_id) == 1:
            return f"{attacker.name} has menace: it can't be blocked except by two or more creatures."
    return None


def _because(obj: Obj, source: str) -> str:
    return "" if source == obj.name else f" ({source} says so)"


def summoning_sick(game: Game, obj: Obj, lookup, *, attacking: bool = False) -> bool:
    """Rule 302.6, the "summoning sickness" rule: a creature cannot attack, and no ability of it with the tap symbol in
    its cost can be activated, unless it has been under its controller's control continuously since that player's most
    recent turn began; haste lifts both (702.10). Since the player's own turn began, not since this turn did: an Elf
    that arrived on its controller's turn was counted as mana on the next player's. True only where the table knows
    it: of a permanent it knows to be a creature (with `attacking`, whatever is declared as an attacker), with no haste
    by its card, by the auditor's stamp or by what is attached to it ("Equipped creature has haste": a creature given
    Lightning Greaves the turn it came was refused its attack and its own {T}). A card it was told nothing about may
    have haste."""
    known = told.known(obj, lookup)
    if not known or not (attacking or "Creature" in known.get("types", [])):
        return False
    began = game.seats[obj.controller].turn_began
    if obj.entered_turn is not None and began is not None and obj.entered_turn < began:
        return False
    stamped = stamp(obj) or {}
    listed = {str(k).lower() for k in stamped["keywords"]} if isinstance(stamped.get("keywords"), list) else told.keywords(known, ("haste",))
    return "haste" not in listed and not facts(game, obj, lookup)["haste"]


def attack_problem(game: Game, obj: Obj, lookup) -> str | None:
    """Why this creature cannot be declared as an attacker, as far as the table can tell."""
    known = stats(game, obj, lookup)
    if obj.tapped:
        return f"{obj.name} is tapped."
    if known and "defender" in known["keywords"]:
        return f"{obj.name} has defender."
    if summoning_sick(game, obj, lookup, attacking=True):
        return f"{obj.name} has not been under your control since your turn began (rule 302.6) and the table knows of no haste."
    return None


def creatures(game: Game, seat: int) -> list[Obj]:
    """The creatures a seat has in play, as far as the table can tell: by the type line, and whatever lies face down,
    which is a creature while it does (rule 708.2)."""
    return [obj for obj in (game.objects[i] for i in game.battlefield)
            if obj.controller == seat and ("creature" in obj.type_line.lower() or obj.face_down) and not obj.phased_out]


def open_attacks(game: Game, seat: int, lookup) -> list[tuple[Obj, int, list[int]]]:
    """The attacks of `seat`'s that nothing untapped could block, each as (the creature, its power, the seats it is
    open at): a creature the table would let it declare as an attacker (`attack_problem`), with power above zero as
    far as the table knows it, and a living opponent none of whose untapped creatures could block it
    (`block_problem`: tapped, no flying or reach against a flier, a card that says it can't block, an attacker that
    can't be blocked). It is the one attack that can be called open without judging a combat. A creature of which a
    card in play says something about attacking that the table cannot check ("can't attack unless ...") is left out,
    and a blocker of which a card says something about blocking that it cannot check (protection, fear) counts as one
    that could block."""
    found = []
    facing = {other.index: [obj for obj in creatures(game, other.index) if not obj.tapped] for other in game.seats if other.index != seat and other.status == "alive"}
    for obj in creatures(game, seat):
        known = stats(game, obj, lookup)
        if not known or known["power"] <= 0 or attack_problem(game, obj, lookup) is not None or (lookup and said(game, lookup, "attack", [obj.id])):
            continue
        at = [other for other, blockers in facing.items() if all(block_problem(game, blocker, obj, lookup) for blocker in blockers)]
        if at:
            found.append((obj, known["power"], at))
    return found


# A note a player put on a creature that says, flatly, that it can't be blocked: Rogue's Passage, written down as its player resolved it.
_NOTED_UNBLOCKABLE = re.compile(r"\b(?:can(?:'|’)?t|cannot) be blocked\b(?! (?:by|except|unless|as long|if)\b)|\bunblockable\b", re.IGNORECASE)


def block_problem(game: Game, blocker: Obj, attacker: Obj, lookup) -> str | None:
    """Why this creature cannot block that one, as far as the table can tell: from the numbers and keywords, from what the
    card data says flatly of either ("This creature can't block.", "Enchanted creature can't be blocked."), and from a
    note on the attacker that says it can't be blocked."""
    mine, theirs = stats(game, blocker, lookup), stats(game, attacker, lookup)
    if blocker.tapped:
        return f"{blocker.name} is tapped."
    if mine and theirs and "flying" in theirs["keywords"] and not mine["keywords"] & {"flying", "reach"}:
        return f"{attacker.name} has flying and {blocker.name} has neither flying nor reach."
    if source := facts(game, blocker, lookup)["cant_block"]:
        return f"{blocker.name} can't block{_because(blocker, source)}."
    if source := facts(game, attacker, lookup)["unblockable"]:
        return f"{attacker.name} can't be blocked{_because(attacker, source)}."
    noted = next((str(note.get("text", "")) for note in attacker.annotations if _NOTED_UNBLOCKABLE.search(str(note.get("text", "")))), None)
    if noted:
        return f"{attacker.name} carries the note \"{noted}\"."
    return None
