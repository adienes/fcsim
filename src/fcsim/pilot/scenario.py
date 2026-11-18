"""A pilot scenario: one table position, written down, with the decision it puts to one seat.

A scenario is a JSON object in a file of `suite/`; the file's name is its tier.

    id, about            its name, and one sentence on the position and the answer a strong player gives
    from                 where the mistake was seen in a real game, if it was: a finding of FINDINGS.md, the general guide
    decision             what the seat is asked: "opening" (keep or mulligan), "main" (its own turn), "respond"
                         (another player's spell or attack, and it may act or pass), "blocks"
    seats                [{"name", "commander"}, ...] in turn order; every seat plays a legal 100-card deck: its
                         commander's list under `suite/decks/`, with the cards the scenario names for it put in
    pilot                the name of the seat that is measured
    active, round, step  whose turn it is (default: the pilot's), that player's own turn number, and the step
    turns                number of consecutive table turns to play, including the starting turn (default 1)
    life, commander_casts, land_plays, ledger
    commanders_in_play   [seat names], or {seat name: {"tapped", "counters"}}: whose commander is on the battlefield
    battlefield, hand, graveyard, exile       {seat name: [card name | {"card" | "token", "count", "tapped", "new",
                         "counters", "notes", "damage", "attached_to", "owner"}]}
    library              {seat name: [card names]}: the top of that library, first card first
    hooks                what the table has been told of the cards in play, as an auditor writes it (`Table.apply_hooks`):
                         [{"source": card name, "kind", "on" | "step", "text", ...}]. A trigger with a hook is offered by
                         the table; one without is the pilot's to remember, as in a game
    script               [[seat name, tool, args], ...]: what happens before the pilot is asked, each a call the table
                         accepts; "@Card Name" is that seat's handle for the card, "$Card Name" the stack item.
                         ["*", "pass_until", {"seat", "step"}] has everybody pass, attack with nothing and take combat
                         damage as the table works it out, until that seat has priority in that step of its own turn;
                         ["*", "next_turn"] has them do so until the next turn has begun, wherever the table then waits
    blocks               [{"blocker", "attacker"}]: how the other seats block if the pilot attacks them, by card name;
                         a block whose attacker did not come, or that the table refuses, is not made
    expect               the checks its outcome must pass (`checks`)
    lines                {"right": line, "wrong": line}: a line that is right and one that is the mistake, as a
                         scripted pilot plays them (`scripted`). They prove the checks measure what they say, and
                         no pilot is ever shown them.
    as_plan              true where the right line can be made as one `plan` call (nothing in it waits on another
                         player or on a card not yet seen): it is then also played that way, and must pass as well

The position is put on a real table directly, as the auditor's scenarios are, and then played on by the game's own
driver. Nothing here asks a model anything.

The lists under `suite/decks/` were made once from the card data and are kept as written, so that a scenario shows the
same deck whatever the card data's popularity ranks say next year: for each commander, the 38 most played noncreature
spells and the 25 most played creatures within its colours (EDHREC rank; mana value seven or less; no game changers),
Command Tower, and basic lands to 36. A pilot is shown its list at the head of every session, and a hundred cards that
look like a deck are part of what a game puts to it: asked whether to keep two lands, it reads how many the list has.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from ..audit.suite import load_scenarios as read_suite
from ..cards import CardDatabase, Deck, parse_decklist, resolve, validate_deck
from ..play.gamedir import table_lookup
from ..table import STEPS, ScriptedRunner, Table, mutations
from ..table.model import Control, Obj
from .checks import check_problems

SUITE_DIR = Path(__file__).with_name("suite")
DECKS_DIR = SUITE_DIR / "decks"
DECISIONS = ("opening", "main", "respond", "blocks")
ZONES = ("battlefield", "hand", "graveyard", "exile")
_BASICS = {"W": "Plains", "U": "Island", "B": "Swamp", "R": "Mountain", "G": "Forest"}
_KEYS = {"id", "tier", "about", "from", "decision", "seats", "pilot", "active", "round", "step", "turns", "life", "commander_casts", "land_plays",
         "commanders_in_play", "ledger", "hooks", *ZONES, "library", "script", "blocks", "expect", "lines", "as_plan", "seed"}
# What a seat does when all it does is let the game go by.
_QUIET = {"priority": ("pass_priority", {}), "declare_attackers": ("declare_attackers", {}), "declare_blockers": ("declare_blockers", {}),
          "combat_damage": ("combat_damage", {"as_proposed": True}), "discard": ("finish_step", {})}


def load_scenarios(directory: Path = SUITE_DIR) -> list[dict]:
    """The pilot suite's scenarios, read as the audit suite's are: each file of the directory is a tier."""
    return read_suite(directory)


@dataclass
class Position:
    """A scenario on a table: the table, the seats' names and decks, and the seat that is measured."""
    table: Table
    names: list[str]
    decks: list[Deck]
    pilot: int
    scenario: dict
    news_from: int = 0   # the journal's length when the position stood: what the script did after it is news to the pilot


def _specs(scenario: dict, name: str, zones=(*ZONES, "library")) -> list[dict]:
    return [{"card": spec} if isinstance(spec, str) else spec for zone in zones for spec in scenario.get(zone, {}).get(name, [])]


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def deck_for(scenario: dict, seat: int, database: CardDatabase) -> Deck:
    """The seat's list: its commander's list from `suite/decks/`, in which the cards the scenario names for the seat take
    the place of its last spells, and of basic lands where the scenario wants more of one than the list has. A
    commander with no list there plays its commander, the scenario's cards and basic lands of its colours."""
    told = scenario["seats"][seat]
    commander = database.get(told["commander"])
    counts: dict[str, int] = {}
    for holder in scenario["seats"]:  # its own cards wherever they are, and those of its cards another seat controls
        for spec in _specs(scenario, holder["name"], (*ZONES, "library") if holder is told else ZONES):
            if spec.get("card") and spec["card"] != commander.name and spec.get("owner", holder["name"]) == told["name"]:
                counts[spec["card"]] = counts.get(spec["card"], 0) + spec.get("count", 1)
    path = DECKS_DIR / f"{_slug(commander.name)}.txt"
    base = [(entry.name, entry.count) for entry in parse_decklist(path.read_text(encoding="utf-8")).main] if path.is_file() else []
    basics = [name for name, _ in base if name in _BASICS.values()] or [_BASICS[c] for c in "WUBRG" if c in commander.color_identity] or ["Wastes"]
    spells = [name for name, _ in base if name not in basics and name not in counts]
    lands = {name: max(count - counts.get(name, 0), 0) for name, count in base if name in basics}
    room = 99 - sum(counts.values())
    for index in range(max(room - sum(lands.values()) - len(spells), 0)):  # no list, or a short one: basics make up the hundred
        lands[basics[index % len(basics)]] = lands.get(basics[index % len(basics)], 0) + 1
    while sum(lands.values()) > room and any(lands.values()):
        lands[max(lands, key=lands.get)] -= 1
    spells = spells[:max(room - sum(lands.values()), 0)]
    listed = {**counts, **dict.fromkeys(spells, 1)}
    for name, count in lands.items():
        listed[name] = listed.get(name, 0) + count
    return resolve(parse_decklist("\n".join(f"{n} {name}" for name, n in listed.items() if n) + f"\n\n1 {commander.name}\n"), database)


def _take(game, seat: int, spec: dict, zone: str, lookup) -> list[Obj]:
    """Put what a spec names into a zone: a card comes out of its owner's library, where the deck has it; a token is
    made as an effect would make it."""
    made = []
    for _ in range(spec.get("count", 1)):
        if spec.get("token"):
            obj = mutations.create_token(game, seat, dict(spec["token"]))
        else:
            owner = spec.get("owner_seat", seat)
            found = next((i for i in game.seats[owner].library if game.objects[i].name == spec["card"]), None)
            if found is None:
                raise ValueError(f"{spec['card']} is not in {game.seats[owner].name}'s library to be put in {zone}.")
            obj = game.objects[found]
            game.seats[owner].library.remove(found)
            obj.zone, obj.controller = zone, seat if zone == "battlefield" else owner
            (game.battlefield if zone == "battlefield" else getattr(game.seats[owner], zone)).append(obj.id)
            obj.type_line = obj.type_line or str((lookup(obj.name) or {}).get("type_line", ""))
        obj.public, obj.known_by = zone != "hand", {obj.owner} if zone == "hand" else set()
        obj.counters = dict(spec.get("counters", {}))   # a suspended card has its counters in exile
        if zone == "battlefield":
            obj.tapped, obj.damage = bool(spec.get("tapped")), spec.get("damage", 0)
            obj.annotations = [{"text": n, "expires": "eot"} if isinstance(n, str) else n for n in spec.get("notes", [])]
            obj.entered_turn = game.turn.number if spec.get("new") else 0   # this turn, or since before anyone's last turn began
        made.append(obj)
    return made


def _empty_hand(game, seat) -> None:
    for obj_id in list(seat.hand):
        seat.hand.remove(obj_id)
        seat.library.append(obj_id)
        game.objects[obj_id].zone, game.objects[obj_id].known_by = "library", set()


def _quietly(table: Table, there, what: str) -> None:
    """Everybody does the least the table will take, turn after turn, until `there()` says the table is where it should be."""
    for _ in range(400):
        if table.awaiting_audit:
            table.release()
            continue
        if there():
            return
        holder, kind = table.expected()[0]
        if kind not in _QUIET:
            raise ValueError(f"{what}: the table waits for {table.game.seats[holder].name} ({kind}), which nobody does quietly")
        tool, args = _QUIET[kind]
        if "error" in (result := table.act(holder, tool, args)):
            raise ValueError(f"{what}: {table.game.seats[holder].name} could not `{tool}`: {result['error']['message']}")
    raise ValueError(f"{what}: the table never came to it")


def _pass_until(table: Table, seat: int, step: str) -> None:
    """Until `seat` has priority in `step` of its own turn."""
    def there() -> bool:
        turn = table.game.turn
        return (*table.expected()[0], turn.active, turn.step) == (seat, "priority", seat, step) and not table.game.stack
    _quietly(table, there, f"pass_until {table.game.seats[seat].name}'s {step} step")


def _next_turn(table: Table) -> None:
    """Until the next turn has begun: its untap is done, and the table waits for whatever its upkeep brings first."""
    began = table.game.turn.number
    _quietly(table, lambda: table.game.turn.number > began, "next_turn")


def build(scenario: dict, database: CardDatabase) -> Position:
    """The scenario's position on a table, with what its script says the others did already done. The setting up is
    logged by nobody; the script is, since it is what the pilot is told has just happened."""
    names = [seat["name"] for seat in scenario["seats"]]
    count, pilot = len(names), names.index(scenario["pilot"])
    active = names.index(scenario.get("active", scenario["pilot"]))
    decks = [deck_for(scenario, seat, database) for seat in range(count)]
    lookup = table_lookup(database)
    table = Table([{"name": name, "commanders": [c.name for c in deck.commanders], "library": [c.name for c in deck.library()]}
                   for name, deck in zip(names, decks, strict=True)], seed=scenario.get("seed", 1), first=active, gated="turn", card_lookup=lookup)
    by_name = {name: index for index, name in enumerate(names)}

    def place(zone: str) -> None:
        game, placed = table.game, {}
        for name, specs in scenario.get(zone, {}).items():
            for spec in specs:
                spec = {"card": spec} if isinstance(spec, str) else dict(spec)
                if spec.get("owner"):
                    spec["owner_seat"] = by_name[spec["owner"]]
                for obj in _take(game, by_name[name], spec, zone, lookup):
                    placed[obj.name] = obj
                    if spec.get("attached_to"):
                        obj.attached_to = placed[spec["attached_to"]].id

    if scenario["decision"] == "opening":
        # The table has dealt, and waits for every seat to keep or mulligan. The seven the scenario is about replace the deal.
        for name in scenario.get("hand", {}):
            _empty_hand(table.game, table.game.seats[by_name[name]])
        place("hand")
        return Position(table, names, decks, pilot, scenario, len(table.events))
    for seat in range(count):
        table.act(seat, "keep")
    game = table.game
    own_turn, step = scenario.get("round", 5), scenario.get("step", "main1")
    for seat in game.seats:
        _empty_hand(game, seat)
        seat.life = scenario.get("life", {}).get(seat.name, 40)
        seat.commander_casts = dict(scenario.get("commander_casts", {}).get(seat.name, {}))
        seat.turns_taken = own_turn - (1 if seat.index > active else 0)   # seat 0 began the game
    game.turn.number, game.turn.active, game.turn.step = (own_turn - 1) * count + active + 1, active, step
    for seat in game.seats:   # each player's most recent turn, counted back from this one in turn order; none for a seat that has had no turn
        seat.turn_began = game.turn.number - (active - seat.index) % count if seat.turns_taken else None
    game.turn.remaining, game.turn.passed, game.turn.land_plays = list(STEPS[STEPS.index(step) + 1:]), [], scenario.get("land_plays", 0)
    game.control = Control("turn_action", [active], {"action": step}) if step in ("declare_attackers", "combat_damage") else Control("priority", [active])
    for zone in ZONES:
        place(zone)
    in_play = scenario.get("commanders_in_play", [])
    for name, how in (in_play.items() if isinstance(in_play, dict) else dict.fromkeys(in_play, {}).items()):
        seat = game.seats[by_name[name]]
        for obj_id in list(seat.command):
            seat.command.remove(obj_id)
            obj = game.objects[obj_id]
            obj.zone, obj.entered_turn = "battlefield", 0
            obj.tapped, obj.counters = bool(how.get("tapped")), dict(how.get("counters", {}))
            game.battlefield.append(obj_id)
    for name, cards in scenario.get("library", {}).items():  # the top of a library, where a draw matters
        seat = game.seats[by_name[name]]
        for position, card in enumerate(cards):
            found = next(i for i in seat.library[position:] if game.objects[i].name == card)
            seat.library.remove(found)
            seat.library.insert(position, found)
    game.ledger += scenario.get("ledger", [])
    if scenario.get("hooks"):
        table.apply_hooks(scenario["hooks"])
    runner, stood = ScriptedRunner(table), len(table.events)
    for who, tool, *rest in scenario.get("script", []):
        if tool == "pass_until":
            _pass_until(table, by_name[rest[0]["seat"]], rest[0]["step"])
        elif tool == "next_turn":
            _next_turn(table)
        else:
            runner.step(by_name[who], tool, rest[0] if rest else None)
    return Position(table, names, decks, pilot, scenario, stood)


def problems(scenario: dict, database: CardDatabase) -> list[str]:
    """What is wrong with a scenario as written, before anybody plays it: a key or a check outside the vocabulary, a card
    the data does not know, a deck that is not a legal Commander deck, a position the table would not be in."""
    found = [f"unknown key {key!r}" for key in scenario if key not in _KEYS]
    if scenario.get("decision") not in DECISIONS:
        return [*found, f"decision must be one of {', '.join(DECISIONS)}"]
    names = [seat["name"] for seat in scenario.get("seats", [])]
    if not 2 <= len(names) <= 4 or scenario.get("pilot") not in names or scenario.get("active", scenario.get("pilot")) not in names:
        return [*found, "seats must be two to four, and the pilot and the active player among them"]
    turns = scenario.get("turns", 1)
    if type(turns) is not int or turns not in (1, 2) or (scenario["decision"] == "opening" and turns != 1):
        found.append("turns must be one or two, and one for an opening hand")
    for zone in (*ZONES, "library", "life", "commander_casts"):
        found += [f"{zone}: no seat called {name!r}" for name in scenario.get(zone, {}) if name not in names]
    for name in names:
        found += [f"no card named {spec['card']!r}" for spec in _specs(scenario, name) if spec.get("card") and database.find(spec["card"]) is None]
    found += check_problems(scenario.get("expect"), names)
    found += [f"no {which} line" for which in ("right", "wrong") if which not in scenario.get("lines", {})]
    if found:
        return found
    for seat, name in enumerate(names):
        found += [f"{name}'s deck: {issue.message}" for issue in validate_deck(deck_for(scenario, seat, database), database) if issue.severity == "error"]
    if found:
        return found
    try:
        position = build(scenario, database)
    except Exception as error:  # noqa: BLE001 - whatever stops the position being set up is the finding
        return [f"the position cannot be set up: {type(error).__name__}: {error}"]
    game = position.table.game
    if scenario["decision"] == "opening":
        hand = game.seats[position.pilot].hand
        if len(hand) != 7 or game.control.kind != "setup":
            found.append(f"an opening hand is seven cards before the game begins; this is {len(hand)}")
        return found
    found += [f"{seat.name} begins at {seat.life} life" for seat in game.seats if seat.life <= 0]
    # Seven at most as a turn begins, and the player whose turn it is has drawn for it.
    found += [f"{seat.name} holds {len(seat.hand)} cards" for seat in game.seats if len(seat.hand) > 7 + (seat.index == game.turn.active)]
    for seat in game.seats:
        lands = sum(1 for i in game.battlefield if game.objects[i].controller == seat.index and "Land" in game.objects[i].type_line.split("—")[0])
        if lands > seat.turns_taken + 2:
            found.append(f"{seat.name} has {lands} lands in play on its turn {seat.turns_taken}: more than a land a turn and two besides")
    return found
