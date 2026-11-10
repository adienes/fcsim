"""The arithmetic of combat, which depends on no card's text once the numbers are known.

The table knows no card text, but it is told each card's printed power, toughness and keywords,
it counts +1/+1 and -1/-1 counters itself, and the auditor stamps creatures with their current
values when other cards change them. From those it can work out who deals what to whom, who dies
and who gains life. It offers that as a proposal: the attacking player accepts it, or deals the
damage by hand when a card changes how combat works (prevention, protection, "assigns damage equal
to its toughness"), which the table cannot see. No model does sums it does not have to.
"""

from __future__ import annotations

from collections.abc import Callable

from . import ledger, rules
from .model import Game, Obj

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
    if obj.face_down:
        printed, keywords = {"power": 2, "toughness": 2}, set()
    elif obj.token is not None:
        printed = obj.token
        keywords = {k for k in KEYWORDS if k in str(obj.token.get("text", "")).lower()} | \
            {str(k).lower() for k in obj.token.get("keywords", [])}
    else:
        printed = (lookup(obj.name) if lookup else None) or {}
        keywords = {str(k).lower() for k in printed.get("keywords", [])}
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


def propose_damage(game: Game, lookup: Callable[[str], dict | None] | None) -> dict | None:
    """This combat damage step as the numbers give it, or None if any creature in combat has numbers
    the table does not know. Ids are internal; `needs_choice` lists attackers with several blockers,
    whose division of damage is their controller's to make (the default kills blockers in the order
    they were declared)."""
    turn, fighting = game.turn, _fighting(game)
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

    assignments, new_damage, touched, gains, needs_choice = [], {}, set(), {}, []
    changed, unsure = [], [ledger.said(game, e) for e in ledger.bearing(game, "combat")] if rules.modifiers_apply(game) else []

    def as_the_ledger_has_it(kind: str, amount: int, **about) -> int:
        """An amount of damage or life the table would deal or give by itself, as the replacement effects make it."""
        if not rules.modifiers_apply(game) or amount <= 0:
            return amount
        result = ledger.adjusted(game, ledger.would(game, kind, amount=amount, **about))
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
        assignments.append({"source": source, "target": target, "amount": amount})
        if "obj" in target:
            new_damage[target["obj"]] = new_damage.get(target["obj"], 0) + amount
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
    deaths = [obj_id for obj_id, amount in new_damage.items()
              if obj_id in known and "indestructible" not in known[obj_id]["keywords"]  # a planeswalker or battle attacked is not a creature in combat
              and (obj_id in touched or game.objects[obj_id].damage + amount >= known[obj_id]["toughness"])]
    gains = {who: as_the_ledger_has_it("life", amount, seat=who, delta=amount) for who, amount in gains.items()}
    return {"assignments": assignments, "deaths": deaths, "gains": gains, "another_step": first_step, "needs_choice": needs_choice,
            "first_strike_step": first_step, "strikers": sorted(quick) if first_step else [],
            "basis": sorted({s["basis"] for s in known.values()}), "changed": changed, "unsure": unsure}


def _fighting(game: Game) -> dict[int, dict]:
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
    return [game.objects[i] for i in _in_combat(_fighting(game)) if stats(game, game.objects[i], lookup) is None]


def lost(game: Game) -> list[tuple[int, str]]:
    """The living players the rules say have lost, each with the reason: no life (rule 704.5a), a draw from an empty
    library (704.5b), ten poison counters (704.5c), 21 combat damage from one commander (903.10a). A player whose loss
    the ledger holds (a hook of kind hold with step "loss": Platinum Angel) has not lost, and nobody has while an
    effect the table cannot apply speaks of losing the game."""
    if ledger.bearing(game, "loss"):
        return []
    found = []
    for seat in game.seats:
        if seat.status != "alive" or ledger.hold(game, "loss", seat.index) is not None:
            continue
        lethal = next((f"21 or more commander damage from {source}" for source, n in seat.commander_damage.items() if n >= 21), None)
        reason = f"{seat.life} life, rule 704.5a" if seat.life <= 0 else \
            f"{seat.counters['poison']} poison counters, rule 704.5c" if seat.counters.get("poison", 0) >= 10 else \
            "drew from an empty library, rule 704.5b" if seat.drew_from_empty else lethal
        if reason:
            found.append((seat.index, reason))
    return found


def doomed(game: Game, lookup) -> list[tuple[Obj, str]]:
    """Creatures the state-based actions remove, where the table is sure: toughness 0 or less (rule
    704.5f), or lethal damage marked and no indestructibility (704.5g). It is sure only of a creature
    whose numbers it knows and which carries no note, and only while nothing on the ledger speaks of
    prevention, regeneration or indestructibility; every other case stays with the players."""
    if ledger.bearing(game, "death", present=rules.modifiers_apply(game)):
        return []
    found = []
    for obj in (game.objects[i] for i in game.battlefield):
        if "creature" not in obj.type_line.lower() or obj.annotations or obj.phased_out or obj.face_down:
            continue
        known = stats(game, obj, lookup)
        if known is None:
            continue
        if known["toughness"] <= 0:
            found.append((obj, "has toughness 0 or less and is put into its owner's graveyard (rule 704.5f)"))
        elif obj.damage and obj.damage >= known["toughness"] and "indestructible" not in known["keywords"]:
            found.append((obj, "has lethal damage marked on it and is destroyed (rule 704.5g)"))
    return found


def menace_problem(game: Game, blocks: list[dict], lookup) -> str | None:
    """An attacker with menace that these blocks leave with exactly one blocker."""
    for attacker_id in {b["attacker"] for b in blocks}:
        attacker = game.objects.get(attacker_id)
        known = stats(game, attacker, lookup) if attacker is not None else None
        if known and "menace" in known["keywords"] and sum(1 for b in blocks if b["attacker"] == attacker_id) == 1:
            return f"{attacker.name} has menace: it can't be blocked except by two or more creatures."
    return None


def attack_problem(game: Game, obj: Obj, lookup) -> str | None:
    """Why this creature cannot be declared as an attacker, as far as the table can tell."""
    known = stats(game, obj, lookup)
    keywords = known["keywords"] if known else set()
    if obj.tapped:
        return f"{obj.name} is tapped."
    if known and "defender" in keywords:
        return f"{obj.name} has defender."
    if known and obj.entered_turn == game.turn.number and "haste" not in keywords:  # a card it was told nothing about may have haste
        return f"{obj.name} came under your control this turn and the table knows of no haste."
    return None


def block_problem(game: Game, blocker: Obj, attacker: Obj, lookup) -> str | None:
    mine, theirs = stats(game, blocker, lookup), stats(game, attacker, lookup)
    if blocker.tapped:
        return f"{blocker.name} is tapped."
    if mine and theirs and "flying" in theirs["keywords"] and not mine["keywords"] & {"flying", "reach"}:
        return f"{attacker.name} has flying and {blocker.name} has neither flying nor reach."
    return None
