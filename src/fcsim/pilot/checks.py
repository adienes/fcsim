"""What a pilot did, as the table saw it, and the checks a scenario makes of it.

Nothing here reads a model's words. `Observer` writes down, as each event is committed, the few things a check can be
about: what was cast and at what, lands played, attackers and whom they went at, blocks, hands kept or sent back. When
the scenario is over, `outcome` adds what the table then shows: who is alive, where each card is, what mana the pilot
left untapped, and how many tool calls it made and had refused.

A scenario's `expect` is a list of checks that must all hold. Each check is one key of a small closed vocabulary:

    {"cast": NAME, "target": NAME | {"seat": NAME}}   the pilot cast it (and, with `target`, at that card, spell or player)
    {"not_cast": NAME}                                the pilot did not cast it
    {"played_land": NAME | true | false}              the pilot played that land (any land; no land)
    {"attacked": {"seat": NAME, "with": [NAMES], "min_power": N, "min_attackers": N}}
                                                      the pilot attacked that player: with those creatures among the
                                                      attackers, with at least that much printed power in all
    {"attackers_max": N, "seat": NAME}                the pilot declared at most N attackers (at that player)
    {"blocked": {"attacker": NAME, "with": NAME}}     the pilot blocked that attacker (with that creature)
    {"blocks_max": N}                                 the pilot declared at most N blockers
    {"kept": true | false}                            the pilot kept, or sent back, the hand the scenario dealt it
    {"responded": true | false}                       the pilot cast or activated something while another player's spell
                                                      or ability was on the stack, or on another player's turn
    {"opponent_eliminated": NAME}                     that player is out of the game
    {"survived": true}                                the pilot is still in it
    {"zone": {"card": NAME, "is": ZONE}}              where that card ended: battlefield, graveyard, exile, hand, command, library
    {"count": {"card": NAME, "zone": ZONE, "is": N}}  how many cards or tokens of that name ended there
    {"tokens_made": {"token": NAME, "is": N}}         how many tokens of that name were made while the scenario was played,
                                                      wherever they are now: a token that left the battlefield is nowhere
    {"life": {"seat": NAME, "is": N}}                 that player's life total as the scenario ended
    {"counters": {"card": NAME | "seat": NAME, "kind": KIND, "is": N}}
                                                      the counters of that kind on the cards of that name, wherever they
                                                      are, or on everything that player controls, in all
    {"hand": {"seat": NAME, "is": N, "max": N}}       the cards in that player's hand (exactly N; at most N)
    {"mana_unspent_max": N}                           the mana of the pilot's sources left untapped as its turn ended
    {"tool_calls_max": N}, {"errors_max": N}          tool calls the pilot made, and calls the table refused
    {"any": [[checks], [checks]]}                     several acceptable lines: every check of at least one list holds

A name is a card's name as printed, and a seat its player's name or its number. Power is the printed power (a token's own), with +1/+1 and -1/-1 counters: what
the table itself counts, and no effect a card's text adds.
"""

from __future__ import annotations

from ..table import Table, mana, mechanics, mutations


class Observer:
    """The facts of a scenario as it is played. `see` is given each event as the table commits it."""

    def __init__(self, table: Table, pilot: int):
        self.table, self.pilot, self.facts, self.start = table, pilot, [], len(table.events)
        self.unspent: int | None = None
        self.tokens = {obj.uid for obj in table.game.objects.values() if obj.token is not None}   # those the position began with
        self.made: dict[str, int] = {}

    def _name(self, obj_id) -> str | None:
        game = self.table.game
        obj = game.objects.get(obj_id) or mutations.successor(game, obj_id)
        return obj.name if obj is not None else None

    def _target(self, target: dict) -> dict:
        game = self.table.game
        if "seat" in target:
            return {"seat": game.seats[target["seat"]].name}
        if "item" in target:
            item = next((i for i in game.stack if i.id == target["item"]), None)
            return {"name": item.source_name if item else None, "controller": game.seats[item.controller].name if item else None}
        obj = game.objects.get(target.get("obj"))
        return {"name": obj.name if obj else None, "controller": game.seats[obj.controller].name if obj else None}

    def _power(self, obj_id) -> int:
        game = self.table.game
        known = mechanics.stats(game, game.objects[obj_id], self.table.card_lookup) if obj_id in game.objects else None
        return known["power"] if known else 0

    def see(self, event: dict) -> None:
        game, seat, tool, args = self.table.game, event["seat"], event["tool"], event["args"]
        for obj in [obj for obj in game.objects.values() if obj.token is not None and obj.uid not in self.tokens]:
            self.tokens.add(obj.uid)   # made by whoever acted, or by the table as a script resolved: counted as it appears
            self.made[obj.name] = self.made.get(obj.name, 0) + 1
        if seat is None:
            return
        fact = {"seat": seat, "tool": tool, "turn": event["turn"], "step": event["step"]}
        others = [item for item in game.stack if item.controller != seat]
        if tool in ("cast", "activate") and not args.get("mana_ability"):
            name = game.stack[-1].source_name if game.stack else self._name(args.get("card") or args.get("source"))
            self.facts.append({**fact, "card": name, "targets": [self._target(t) for t in args.get("targets", [])],
                               "responding": bool(others) or (event["turn"] > 0 and game.turn.active != seat)})
        elif tool == "play_land":
            self.facts.append({**fact, "card": self._name(args.get("card"))})
        elif tool == "declare_attackers":
            self.facts.append({**fact, "attacks": [{"card": self._name(a["attacker"]), "power": self._power(a["attacker"]), **self._target(a["target"])}
                                                   for a in args.get("attacks", [])]})
        elif tool == "declare_blockers":
            self.facts.append({**fact, "blocks": [{"with": self._name(b["blocker"]), "attacker": self._name(b["attacker"])} for b in args.get("blocks", [])]})
        elif tool in ("keep", "mulligan"):
            self.facts.append(fact)

    def turn_ended(self) -> None:
        """The pilot's own turn is over and nothing of its has untapped since: the mana it left."""
        game = self.table.game
        if self.unspent is None and game.seats[self.pilot].status == "alive":
            self.unspent = sum(made["amount"] for obj in (game.objects[i] for i in game.battlefield)
                               if obj.controller == self.pilot and not obj.tapped and (made := mana.source(game, obj, self.table.card_lookup)))

    def outcome(self, *, tool_calls: int = 0, errors: int = 0) -> dict:
        game = self.table.game
        where = {}
        for obj in game.objects.values():
            where.setdefault(obj.name, []).append(obj.zone)
        return {"pilot": self.pilot, "names": [seat.name for seat in game.seats], "facts": self.facts,
                "status": {seat.name: seat.status for seat in game.seats}, "life": {seat.name: seat.life for seat in game.seats},
                "hand": {seat.name: len(seat.hand) for seat in game.seats},
                # Every card and token that carries a counter, with who controls it if it is in play.
                "counters": [{"card": obj.name, "controller": game.seats[obj.controller].name if obj.zone == "battlefield" else None, **obj.counters}
                             for obj in game.objects.values() if obj.counters],
                "where": where, "made": dict(self.made), "unspent": self.unspent, "tool_calls": tool_calls, "errors": errors}


def _seat(outcome: dict, seat) -> str | None:
    """A seat as a check may give it, by name or by number, as its name."""
    return outcome["names"][seat] if isinstance(seat, int) and 0 <= seat < len(outcome["names"]) else seat


def _mine(outcome: dict, tool: str) -> list[dict]:
    return [fact for fact in outcome["facts"] if fact["seat"] == outcome["pilot"] and fact["tool"] == tool]


def _aimed(outcome: dict, fact: dict, target) -> bool:
    if target is None:
        return True
    wanted = {"seat": _seat(outcome, target["seat"])} if isinstance(target, dict) else {"name": target}
    return any(all(aim.get(key) == value for key, value in wanted.items()) for aim in fact["targets"])


def _cast(outcome: dict, spec: dict) -> str | None:
    casts = [f for f in _mine(outcome, "cast") + _mine(outcome, "activate") if f["card"] == spec["cast"]]
    if not casts:
        return f"{spec['cast']} was not cast"
    if not any(_aimed(outcome, f, spec.get("target")) for f in casts):
        aims = "; ".join(str(t.get("name") or t.get("seat")) for f in casts for t in f["targets"]) or "nothing"
        return f"{spec['cast']} was cast at {aims}, not at {spec['target']}"
    return None


def _not_cast(outcome: dict, spec: dict) -> str | None:
    return f"{spec['not_cast']} was cast" if any(f["card"] == spec["not_cast"] for f in _mine(outcome, "cast")) else None


def _played_land(outcome: dict, spec: dict) -> str | None:
    wanted, played = spec["played_land"], [f["card"] for f in _mine(outcome, "play_land")]
    if wanted is False:
        return f"a land was played ({', '.join(map(str, played))})" if played else None
    if not played:
        return "no land was played"
    return None if wanted is True or wanted in played else f"the land played was {', '.join(map(str, played))}, not {wanted}"


def _attacks(outcome: dict, seat=None) -> list[dict]:
    return [a for f in _mine(outcome, "declare_attackers") for a in f["attacks"] if seat is None or a.get("seat") == _seat(outcome, seat)]


def _attacked(outcome: dict, spec: dict) -> str | None:
    wanted = spec["attacked"]
    sent = _attacks(outcome, wanted.get("seat"))
    whom = _seat(outcome, wanted.get("seat")) or "anybody"
    if not sent:
        return f"no attack at {whom}"
    missing = [name for name in wanted.get("with", []) if name not in [a["card"] for a in sent]]
    if missing:
        return f"{', '.join(missing)} did not attack {whom}"
    power = sum(a["power"] for a in sent)
    if power < wanted.get("min_power", 0):
        return f"{power} power attacked {whom}, under the {wanted['min_power']} wanted"
    if len(sent) < wanted.get("min_attackers", 0):
        return f"{len(sent)} creature(s) attacked {whom}, under the {wanted['min_attackers']} wanted"
    return None


def _attackers_max(outcome: dict, spec: dict) -> str | None:
    sent = _attacks(outcome, spec.get("seat"))
    return None if len(sent) <= spec["attackers_max"] else \
        f"{len(sent)} attacker(s) ({', '.join(str(a['card']) for a in sent)})" + (f" at {_seat(outcome, spec['seat'])}" if spec.get("seat") is not None else "") + f", over the {spec['attackers_max']} allowed"


def _blocked(outcome: dict, spec: dict) -> str | None:
    wanted, made = spec["blocked"], [b for f in _mine(outcome, "declare_blockers") for b in f["blocks"]]
    if any(b["attacker"] == wanted["attacker"] and wanted.get("with", b["with"]) == b["with"] for b in made):
        return None
    return f"{wanted['attacker']} was not blocked" + (f" by {wanted['with']}" if wanted.get("with") else "")


def _blocks_max(outcome: dict, spec: dict) -> str | None:
    made = [b for f in _mine(outcome, "declare_blockers") for b in f["blocks"]]
    return None if len(made) <= spec["blocks_max"] else f"{len(made)} block(s) ({', '.join(str(b['with']) for b in made)}), over the {spec['blocks_max']} allowed"


def _kept(outcome: dict, spec: dict) -> str | None:
    first = next((f["tool"] for f in outcome["facts"] if f["seat"] == outcome["pilot"] and f["tool"] in ("keep", "mulligan")), None)
    if first is None:
        return "the hand was neither kept nor sent back"
    return None if (first == "keep") == spec["kept"] else "the hand was kept" if first == "keep" else "the hand was sent back"


def _responded(outcome: dict, spec: dict) -> str | None:
    did = [f["card"] for f in _mine(outcome, "cast") + _mine(outcome, "activate") if f["responding"]]
    if spec["responded"]:
        return None if did else "nothing was cast or activated in response"
    return f"{', '.join(map(str, did))} was cast or activated in response" if did else None


def _opponent_eliminated(outcome: dict, spec: dict) -> str | None:
    name = _seat(outcome, spec["opponent_eliminated"])
    return None if outcome["status"].get(name) == "eliminated" else f"{name} is still in the game, at {outcome['life'].get(name)} life"


def _survived(outcome: dict, spec: dict) -> str | None:
    name = outcome["names"][outcome["pilot"]]
    return None if (outcome["status"][name] == "alive") == spec["survived"] else f"{name} is {outcome['status'][name]}, at {outcome['life'][name]} life"


def _zone(outcome: dict, spec: dict) -> str | None:
    wanted = spec["zone"]
    zones = outcome["where"].get(wanted["card"], [])
    return None if wanted["is"] in zones else f"{wanted['card']} is in {', '.join(zones) or 'no zone'}, not {wanted['is']}"


def _count(outcome: dict, spec: dict) -> str | None:
    wanted = spec["count"]
    found = outcome["where"].get(wanted["card"], []).count(wanted["zone"])
    return None if found == wanted["is"] else f"{found} {wanted['card']} in {wanted['zone']}, not {wanted['is']}"


def _tokens_made(outcome: dict, spec: dict) -> str | None:
    wanted = spec["tokens_made"]
    found = outcome["made"].get(wanted["token"], 0)
    return None if found == wanted["is"] else f"{found} {wanted['token']} token(s) were made, not {wanted['is']}"


def _life(outcome: dict, spec: dict) -> str | None:
    name = _seat(outcome, spec["life"]["seat"])
    return None if outcome["life"].get(name) == spec["life"]["is"] else f"{name} is at {outcome['life'].get(name)} life, not {spec['life']['is']}"


def _counters(outcome: dict, spec: dict) -> str | None:
    wanted = spec["counters"]
    whose = {"controller": _seat(outcome, wanted["seat"])} if "seat" in wanted else {"card": wanted["card"]}
    found = sum(entry.get(wanted["kind"], 0) for entry in outcome["counters"] if all(entry[key] == value for key, value in whose.items()))
    on = f"what {whose['controller']} controls" if "seat" in wanted else wanted["card"]
    return None if found == wanted["is"] else f"{found} {wanted['kind']} counter(s) on {on}, not {wanted['is']}"


def _hand(outcome: dict, spec: dict) -> str | None:
    wanted = spec["hand"]
    name = _seat(outcome, wanted["seat"])
    held = outcome["hand"].get(name)
    if "is" in wanted and held != wanted["is"]:
        return f"{name} holds {held} card(s), not {wanted['is']}"
    return f"{name} holds {held} card(s), over the {wanted['max']} allowed" if "max" in wanted and held > wanted["max"] else None


def _mana_unspent_max(outcome: dict, spec: dict) -> str | None:
    if outcome["unspent"] is None:
        return "the pilot's turn never ended, so what it left is not known"
    return None if outcome["unspent"] <= spec["mana_unspent_max"] else f"{outcome['unspent']} mana left untapped, over the {spec['mana_unspent_max']} allowed"


def _tool_calls_max(outcome: dict, spec: dict) -> str | None:
    return None if outcome["tool_calls"] <= spec["tool_calls_max"] else f"{outcome['tool_calls']} tool calls, over the {spec['tool_calls_max']} allowed"


def _errors_max(outcome: dict, spec: dict) -> str | None:
    return None if outcome["errors"] <= spec["errors_max"] else f"{outcome['errors']} call(s) refused by the table, over the {spec['errors_max']} allowed"


def _any(outcome: dict, spec: dict) -> str | None:
    failures = [failed(outcome, line) for line in spec["any"]]
    return None if any(not f for f in failures) else "none of the acceptable lines: " + " | ".join("; ".join(f) for f in failures)


# The vocabulary: each check's key, the other keys it may carry, and what decides it.
CHECKS = {"cast": (("target",), _cast), "not_cast": ((), _not_cast), "played_land": ((), _played_land), "attacked": ((), _attacked),
          "attackers_max": (("seat",), _attackers_max), "blocked": ((), _blocked), "blocks_max": ((), _blocks_max), "kept": ((), _kept),
          "responded": ((), _responded), "opponent_eliminated": ((), _opponent_eliminated), "survived": ((), _survived), "zone": ((), _zone),
          "count": ((), _count), "tokens_made": ((), _tokens_made), "life": ((), _life), "counters": ((), _counters), "hand": ((), _hand),
          "mana_unspent_max": ((), _mana_unspent_max), "tool_calls_max": ((), _tool_calls_max), "errors_max": ((), _errors_max), "any": ((), _any)}


def _key(check: dict) -> str | None:
    found = [key for key in check if key in CHECKS] if isinstance(check, dict) else []
    return found[0] if len(found) == 1 else None


def failed(outcome: dict, checks: list[dict]) -> list[str]:
    """The checks that do not hold, each as the check and what was seen instead; empty when every one holds."""
    missed = [f"{check}: {said}" for check in checks if (said := CHECKS[_key(check)][1](outcome, check))]
    if outcome.get("complete") is False:
        missed.append("the scenario stopped before its final turn ended")
    return missed


def check_problems(checks, names: list[str]) -> list[str]:
    """What is wrong with a list of checks as written: one that is no check of the vocabulary, or carries a key its kind does not take."""
    if not isinstance(checks, list) or not checks:
        return ["expect must be a list of at least one check"]
    found = []
    for check in checks:
        key = _key(check)
        if key is None:
            found.append(f"{check!r} is not one check of the vocabulary ({', '.join(CHECKS)})")
        elif extra := [k for k in check if k != key and k not in CHECKS[key][0]]:
            found.append(f"{check!r}: `{key}` does not take {', '.join(extra)}")
        elif key == "any":
            found += [problem for line in check["any"] for problem in check_problems(line, names)]
    return found
