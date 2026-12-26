"""How each seat was piloted, measured from the journal.

A deck that loses has not shown that it is weak: it may have been played badly. The rubric says how
a game went and the card record what became of each card; neither says whether the pilot kept a
hand it should have sent back, left mana unused beside cards it could have cast, or held creatures
back from a player with no blockers. Those are facts the journal holds, and nobody has to guess at
them: what a seat kept, and on each of its own turns what mana it had, whether it played a land and
whether it held one, what it could pay for of what it held, what it left untapped, and what could
have attacked against what stood in the way.

Everything is asked of the table, so that the record counts as the table counts. Mana is what
`Table.mana_ready` says is ready, and how a card held stands to being paid for is `Table.payability`:
a payment plan over the sources left untapped and, for a card with an additional cost, a way of
paying it on the board. Who could attack, and which attacks nothing untapped could block, are the
table's own answers too (`Table.attackers`, `Table.open_attacks`), and so is whether a land could be
played (`Table.land_play_open`). Only events that stand are read: a line of play a rewind took back
happened to nobody (`GameDirectory.replay`).

Two of the measures need a word each.

An open attack is the one attack the record can call worth making without judging a combat, and the
table says which they are (`mechanics.open_attacks`): a creature with power above zero that could be
declared as an attacker, and a living opponent none of whose untapped creatures could block it. A
creature with no power, one that is tapped or summoning sick, and one that every opponent has a
blocker for are none: whether to send those is the pilot's judgement, and no count is made of it. The board is read as it stood when attackers were declared,
or, in a turn whose player passed through combat and declared none, as the turn's last event up to
that step found it. Who attacked is compared by the creature, not by how many there were.

What a card in hand could be paid with is asked on each of a seat's own turns of every nonland
card it held as its main phase began, its commander in the command zone included: it was cast that
turn; or the table would have taken a payment for it at some point of the seat's main phases; or
the mana for it was never there; or the mana was there in number and the colours were not; or its
additional cost could not be paid. A card that sat in hand for want of a colour looks, in every
other count, like a card nobody wanted to cast.

Each count is read at the moment its player could have done otherwise, and not from how the turn
was left. Ten games' worth of the lines this record printed were opened, and most of the false ones
came of reading the turn after it was over. A land drop is missed with a land in hand while a land
could be played (`Table.land_play_open`): three of four such lines were a land drawn in the end
step. A card is left with the mana for it if the table would take payment for it as the turn's last
event finds its mana, which leaves out a creature that is summoning sick and cannot tap yet, and if
it was in hand before the turn's second main phase was over, which leaves out what an end step
drew. The table asks about a spell with X in its cost at X = 1, and nowhere about a card with no
mana cost, which has no cost to pay (rule 202.1b). A card that takes no mana is no mana left
unused, and an instant that takes none holds none open. An instant or sorcery whose text asks for a
target is told apart and counted in nothing: whether a target was there is in no journal, and a
reanimation spell was twice called castable beside four empty graveyards. And a turn the game ended
or stopped in is told as such, with nothing said of what it left.

They are told, not judged. Holding up an instant is a decision, and so is keeping a creature home:
the record gives the numbers, and the lesson learner and the reviewer weigh them.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import NamedTuple

from ..table import Table, mechanics
from ..table.table import PAYABILITY
from .status import LAND_DROP_ROUNDS, Leavers, lands_in_hand, round_of
from .void import Believed, said

# What a card held as the main phase began came to that turn, the best first: a turn gives a card the best of these it reached.
# All but the first are the table's own answers (`Table.payability`), in its order.
VERDICTS = {"cast": "cast that turn", **dict(zip(PAYABILITY, ("payable and not cast", "payable by its mana, with an additional cost the table cannot check",
                                                              "the mana, and no way to pay its additional cost", "the mana in number, not in colours", "too little mana"),
                                             strict=True))}
_BEFORE_ATTACKERS = ("upkeep", "draw", "main1", "begin_combat", "declare_attackers")   # the steps of a turn up to the one attackers are declared in
_AFTER_COMBAT = ("main2", "end", "cleanup")   # the steps in which the mana a turn is left with is read
_NO_MAIN_PHASE_LEFT = ("end", "cleanup")      # the steps of a turn after its second main phase


class Measure(NamedTuple):
    """One thing counted over a seat's own turns: the name the totals give it, the turns it could have shown in, what
    makes a turn one of them, and how a report says the count and what it is out of."""
    total: str
    could: object
    shows: object
    words: str
    of: str
    marked: bool = True   # whether a turn's own lines point at it ("counted below"): a turn that attacked says so already


def _whole(turn: dict) -> bool:
    return not turn.get("cut_short")   # a turn the game ended or stopped in says nothing of what was left undone


def _early(turn: dict) -> bool:
    return _whole(turn) and turn["round"] <= LAND_DROP_ROUNDS and "lands_it_could_have_played" in turn


def _had_an_open_attack(turn: dict) -> bool:
    return _whole(turn) and bool(turn.get("open_attacks"))


# No land played is a misplay only with a land in hand; with none it is the draw, and no fault of the pilot. Mana left open
# beside an instant is how interaction is held up; with nothing at instant speed in hand it is mana unspent.
MEASURES = {
    "land_drops_missed": Measure("land_drops_missed_with_a_land_in_hand", _early, lambda t: not t["played_land"] and bool(t["lands_it_could_have_played"]),
                                 "land drops missed with a land in hand", f"turns in a seat's first {LAND_DROP_ROUNDS}"),
    "no_land_to_play": Measure("turns_with_no_land_to_play", _early, lambda t: not t["played_land"] and not t["lands_it_could_have_played"],
                               "turns with no land in hand to play (the draw, not the pilot)", f"turns in a seat's first {LAND_DROP_ROUNDS}"),
    "castable_left": Measure("turns_ended_with_a_castable_card_and_the_mana_for_it", _whole,
                             lambda t: bool(t.get("castable_left")) and not t.get("castable_left_at_instant_speed"),
                             "turns ended with a castable card, the mana for it and no instant to hold it for", "turns"),
    "mana_held_for_an_instant": Measure("turns_ended_holding_mana_for_an_instant", _whole,
                                        lambda t: bool(t.get("castable_left_at_instant_speed") and (t.get("untapped_sources") or t.get("mana_floating"))),
                                        "turns ended with mana open beside an instant", "turns"),
    # Of every turn it had a creature that could attack, the last of a game among them: an attack that ended the game was an attack.
    "attacked": Measure("turns_it_attacked", lambda t: bool(t.get("could_attack")), lambda t: bool(t["attacked_with"]),
                        "turns it attacked", "turns it could attack", marked=False),
    "no_attack": Measure("turns_with_attackers_and_no_attack", _had_an_open_attack, lambda t: not t["attacked_with"],
                         "turns with an open attack and no attack declared", "turns it had an open attack"),
    "held_back": Measure("turns_with_attackers_held_back_from_a_player_without_blockers", _had_an_open_attack, lambda t: bool(t.get("stayed_home")),
                         "turns a creature with an open attack stayed home", "turns it had an open attack"),
    "all_in": Measure("turns_ended_with_creatures_but_none_untapped", lambda t: bool(t["attacked_with"]), lambda t: t.get("creatures_left_untapped") == 0,
                      "attacks that left it no untapped creature", "turns it attacked"),
}


def _attacks(table: Table, seat: int, names: list[str]) -> dict:
    """What `seat` could attack with as the table stands, all of it the table's answer: the creatures it would let the
    seat declare, each opponent's untapped creatures, and the open attacks (see the module), by the attacker's id."""
    game = table.game
    facing = {other.index: sum(1 for obj in mechanics.creatures(game, other.index) if not obj.tapped) for other in game.seats if other.index != seat and other.status == "alive"}
    return {"could_attack": [attacker["name"] for attacker in table.attackers(seat)], "untapped_blockers": {names[other]: count for other, count in facing.items()},
            "open": {attack["id"]: {"attacker": attack["name"], "at": [names[other] for other in attack["at"]]} for attack in table.open_attacks(seat)}}


def _sources(table: Table, seat: int) -> list:
    """The permanents of `seat`'s that the table counts as mana ready to spend."""
    return [table.game.objects[table.handles[seat].resolve("c", source["card"])] for source in table.mana_ready(seat) if source["card"] is not None]


_REMINDER = re.compile(r"\([^)]*\)")
_MAY_BE_NONE = re.compile(r"\bup to \w+ (?:other )?targets?\b", re.IGNORECASE)
_A_TARGET = re.compile(r"(?<!\bany )\btargets?\b(?! players?\b| opponents?\b)", re.IGNORECASE)


def asks_for_a_target(type_line: str, text: str) -> bool:
    """Whether casting a card takes a target that may not be there, as far as its type and text say: an Aura, or an
    instant or sorcery every mode of which names a target. "Up to one target" may be none, and a player is always
    there to be the target, so neither counts. The table knows no card's text and no journal says whether a creature
    card lay in a graveyard to be raised: the record can only say that the question was there."""
    if "Aura" in type_line:
        return True
    if "Instant" not in type_line and "Sorcery" not in type_line:
        return False   # a permanent is cast whether or not what it does on entering finds a target
    text = _REMINDER.sub("", text)
    return all(_A_TARGET.search(_MAY_BE_NONE.sub("", mode)) for mode in text.split("•")[1:] or [text])


def _payable(table: Table, seat: int) -> dict[str, dict]:
    """Each nonland card `seat` could cast in the ordinary way now (its hand, its command zone), with what the table
    says of paying for it (`Table.payability`): `can`, one of `VERDICTS` but "cast", and `needs`, the mana it takes."""
    return {entry["name"]: entry for entry in table.payability(seat)}


def _better(verdict: str, other: str | None) -> str:
    order = list(VERDICTS)
    return verdict if other is None or order.index(verdict) < order.index(other) else other


# What a seat did to the game, summed over the whole of it: the names the record gives each sum, and how a report says it.
TEMPO = {"spells_cast": "spells cast", "life_taken_in_combat": "life taken off other players in combat", "life_taken_otherwise": "life taken off other players otherwise"}


def _happened(seats: list[dict], facts: list[dict]) -> None:
    """One event's part of what each seat did to the game, from what the journal says happened in it: the spells a seat
    cast, on any player's turn, and the life its cards took off other players, in combat and otherwise. Life a player
    paid, or lost to a card of its own, is nobody's doing but its own. A journal from before the table recorded what
    happened has no such facts, and its seats' `tempo` stays None: not known, which is not nothing done."""
    for seat in seats:
        seat["tempo"] = seat["tempo"] or dict.fromkeys(TEMPO, 0)
    for fact in facts:
        who = fact.get("controller")
        if who is None:
            continue
        if fact["event"] == "cast":
            seats[who]["tempo"]["spells_cast"] += 1
        elif fact["event"] == "life" and fact.get("delta", 0) < 0:
            cause = fact.get("cause") or {}
            if cause.get("controller") not in (None, who):
                seats[cause["controller"]]["tempo"]["life_taken_in_combat" if cause.get("kind") == "combat" else "life_taken_otherwise"] -= fact["delta"]


class _Cards:
    """What the record asks of a card, by its name: the data the game pinned, and today's where a name is not in it."""

    def __init__(self, directory: Believed) -> None:
        self._lookup = directory.card_lookup()
        self._printed = directory.read("cards.json") if (directory.path / "cards.json").is_file() else {}   # the cards as the game pinned them, text and all

    def told(self, name: str) -> dict:
        return (self._lookup(name) if self._lookup else None) or {}

    def land(self, obj) -> bool:
        return "land" in obj.type_line.lower() or "Land" in self.told(obj.name).get("types", [])

    def quick(self, name: str) -> bool:
        return "Instant" in self.told(name).get("types", []) or "Flash" in self.told(name).get("keywords", [])

    def needs_a_target(self, name: str) -> bool:
        face = ((self._printed.get(name) or {}).get("faces") or [{}])[0]
        return asks_for_a_target(str(face.get("type_line") or ""), str(face.get("oracle_text") or ""))


class _Turn:
    """A turn while it is read, on its way to being a row of its seat's record: begun from the table as the turn began, and
    closed from the table as the next turn began. A turn nobody's row is made of (an eliminated player's) has none."""

    def __init__(self, table: Table, cards: _Cards, names: list[str], earlier: list[dict]) -> None:
        game = table.game
        self.cards, self.names = cards, names
        self.number, self.seat = game.turn.number, game.turn.active
        self.open: dict = {}   # the open attacks, by the attacker's id
        self.attackers: set = set()
        self.declared = False
        self.held: set[str] = set()   # what its player held while a main phase was still to come, or under way
        self.left: dict = {"sources": 0, "floating": 0, "payable": {}}   # the mana, as the last event in or after the second main phase found it
        me = game.seats[self.seat]
        self.row = next((row for row in earlier if row["turn"] == self.number), None)   # a turn the game was rewound into goes on where its record stood
        if self.row is None and self.number >= 1 and me.status == "alive":
            mine = [obj for obj in map(game.objects.get, game.battlefield) if obj.controller == me.index]
            self.row = {"turn": self.number, "round": round_of(game), "life": me.life, "hand": len(me.hand), "lands": sum(map(cards.land, mine)),
                        "other_sources": sum(not cards.land(obj) for obj in _sources(table, me.index)),
                        "played_land": False, "cast": [], "could_attack": None, "attacked_with": 0, "attacked": [], "untapped_blockers": {}, "open_attacks": []}
            earlier.append(self.row)

    def before(self, table: Table, event: dict, mana_costs: dict) -> None:
        """The table as it stood when an event of this turn came, and the event."""
        game, row, seat, step = table.game, self.row, self.seat, table.game.turn.step
        if row is None:
            return
        if step in _BEFORE_ATTACKERS and not self.declared:
            # The board an attack is declared from: read again at each event, so that what stands is the board as attackers were
            # declared, or, in a turn whose player passed through combat, as the last thing happened before it.
            seen = _attacks(table, seat, self.names)
            self.open = seen.pop("open")
            row.update(seen, open_attacks=list(self.open.values()))
        me = game.seats[seat]
        its_chance = step in ("main1", "main2") and game.control.kind == "priority" and game.control.seats == [seat]
        if step not in _NO_MAIN_PHASE_LEFT:
            self.held |= {game.objects[i].name for i in [*me.hand, *me.command]}
        if table.land_play_open(seat):     # the lands it held when it could have played one: the last such moment that it held any
            row["lands_it_could_have_played"] = lands_in_hand(game, seat) or row.get("lands_it_could_have_played", [])
        if its_chance or step in _AFTER_COMBAT or (step == "main1" and "in_hand" not in row):
            payable = _payable(table, seat)
            if step in ("main1", "main2"):
                # What it held as its main phase began, and the best the table said of paying for each while it could have cast it.
                first = {name: entry["can"] for name, entry in payable.items()}
                row["in_hand"] = {name: _better(payable[name]["can"], verdict) if name in payable else verdict for name, verdict in row.get("in_hand", first).items()}
                mana_costs |= {name: self.cards.told(name).get("mana_cost") or "" for name in row["in_hand"]}
            self.left = {"sources": len(_sources(table, seat)), "floating": len(me.pool), "payable": payable}
        if event["seat"] == seat:
            self._did(game, event)

    def _did(self, game, event: dict) -> None:
        row, args = self.row, event["args"]
        if event["tool"] == "play_land":
            row["played_land"] = True
        elif event["tool"] == "cast" and args.get("card") in game.objects:
            row["cast"].append(game.objects[args["card"]].name)
        elif event["tool"] == "declare_attackers":
            attackers = [attack["attacker"] for attack in args.get("attacks", [])]
            self.declared = True
            self.attackers |= set(attackers)
            row["attacked"] += [game.objects[i].name for i in attackers if i in game.objects]
            row["attacked_with"] += len(attackers)

    def close(self, table: Table, cut_short: str | None = None) -> None:
        """The turn is over and nothing of this seat's has untapped since: what it left unused. `cut_short` says why
        a turn never ran its course (the game ended or stopped in it, or its player left): such a turn says nothing of
        what was left undone, so nothing is told of what it left, and it is in none of the totals."""
        game, seat, row, left = table.game, self.seat, self.row, self.left
        if row is None:
            return
        row["stayed_home"] = [attack["attacker"] for obj_id, attack in self.open.items() if obj_id not in self.attackers]
        row["in_hand"] = {name: "cast" if name in row["cast"] else verdict for name, verdict in row.get("in_hand", {}).items()}
        cut_short = "it left the game during this turn" if game.seats[seat].status != "alive" else cut_short
        if cut_short:
            row["cut_short"] = cut_short
            return
        # What it could still have cast is what the table said it could pay for (`Table.payability`) as the turn's last event found
        # its mana, of the cards it held while a main phase was still to be had and that take mana at all. A card whose additional
        # cost the table cannot check, and a spell that asks for a target, are each told apart and counted in nothing.
        castable = [name for name, entry in left["payable"].items() if entry["can"] == "payable" and name in self.held and entry["needs"]]
        slow = [name for name in castable if not self.cards.quick(name)]
        row["untapped_sources"], row["mana_floating"] = left["sources"], left["floating"]   # floating: mana an effect kept past the steps it was made in
        row["castable_left"] = [name for name in slow if not self.cards.needs_a_target(name)]
        row["castable_given_a_target"] = [name for name in slow if self.cards.needs_a_target(name)]
        row["castable_left_at_instant_speed"] = [name for name in castable if self.cards.quick(name)]
        row["castable_by_mana_alone"] = [name for name, entry in left["payable"].items() if entry["can"] == "mana_alone" and name in self.held]
        row["hand_at_end"] = len(game.seats[seat].hand)
        row["creatures_left_untapped"] = sum(1 for obj in mechanics.creatures(game, seat) if not obj.tapped)  # what stands between it and three opponents
        row["life_at_end"] = game.seats[seat].life


def _kept(game, seat: int, bottomed: set, cards: _Cards) -> dict:
    """The opening hand a seat kept, without what it put on the bottom."""
    hand = [game.objects[i] for i in game.seats[seat].hand if i not in bottomed]
    spells = [(obj.name, cards.told(obj.name)) for obj in hand if not cards.land(obj)]
    return {"mulligans": game.seats[seat].mulligans, "cards": [obj.name for obj in hand], "lands": len(hand) - len(spells),
            "mana_rocks": [name for name, told in spells if told.get("produces") and "Artifact" in told.get("types", [])],
            # As the briefing counts it for the pilot deciding: anything of three mana or less that taps for mana, a rock or an elf.
            "cheap_mana": [name for name, told in spells if told.get("produces") and told.get("mana_value", 99) <= 3],
            "plays_costing_two_or_less": [name for name, told in spells if told.get("mana_value", 99) <= 2]}


def _counts(turns: list[dict]) -> dict:
    """Each measure over a seat's turns with the turns it is out of, and the same counts under the names the totals give them."""
    counted = {name: {"count": sum(1 for t in turns if m.could(t) and m.shows(t)), "of": sum(1 for t in turns if m.could(t))} for name, m in MEASURES.items()}
    all_in = MEASURES["all_in"]
    return {"counted": counted, "totals": {
        "turns": len(turns), **{m.total: counted[name]["count"] for name, m in MEASURES.items()},
        "life_lost_after_such_turns": sum(t.get("life_lost_before_next_turn", 0) for t in turns if all_in.could(t) and all_in.shows(t))}}


def pilot_record(game_dir: str | Path) -> dict:
    """Per seat: the hand it kept, one row for each of its own turns, when it left, and totals over the turns."""
    directory = Believed.open(game_dir)
    names, cards, leavers = directory.names, _Cards(directory), Leavers()
    seats = [{"name": name, "kept": None, "turns": [], "left": None, "mana_costs": {}, "tempo": None} for name in names]
    turn: _Turn | None = None

    def before(table: Table, event: dict) -> None:
        nonlocal turn
        game = table.game
        if event["tool"] == "keep" and event["seat"] is not None:
            seats[event["seat"]]["kept"] = _kept(game, event["seat"], set(event["args"].get("bottom") or []), cards)
        leavers.see(game)
        if "facts" in event:
            _happened(seats, event["facts"])
        if turn is None or game.turn.number != turn.number:
            if turn is not None:
                turn.close(table)
            turn = _Turn(table, cards, names, seats[game.turn.active]["turns"])
        turn.before(table, event, seats[turn.seat]["mana_costs"])

    table = directory.replay(before)
    if turn is not None:  # the last turn with an event in it: no later event closed it
        # A game stopped at its cap stops as the next turn begins, with nothing done in it: the turn before ran its course, and is counted.
        turn.close(table, "the game ended on this turn" if table.game.control.kind == "over" else
                   f"the game is void from event {directory.cut}, in this turn" if directory.cut is not None else
                   "the game was stopped during this turn" if table.game.turn.number == turn.number else None)
    leavers.close(table)  # whoever left during the last event, and whoever the table says has lost as the journal ends
    for index, gone in leavers.out.items():
        seats[index]["left"] = {"turn": gone["turn"], "round": gone["round"], "on_the_turn_of": names[gone["active"]] if gone["active"] is not None else None}
    for index, seat in enumerate(seats):
        for row, later in zip(seat["turns"], [*seat["turns"][1:], None], strict=True):  # what the table did to it before it next untapped
            if "life_at_end" in row:
                row["life_lost_before_next_turn"] = max(row["life_at_end"] - (later["life"] if later else table.game.seats[index].life), 0)
        seat |= _counts(seat["turns"])
    return {"directory": str(directory.path), "void": directory.void, "seats": seats}


_AND = "; "   # between the names of cards, which have commas of their own ("Electro, Assaulting Battery")


def _listed(names: list[str]) -> str:
    """Card names in the order they first came, parted by a semicolon, one that comes several times said once with its number: "Island x3"."""
    return _AND.join(name + (f" x{names.count(name)}" if names.count(name) > 1 else "") for name in dict.fromkeys(names))


def _land_drop(turn: dict) -> str:
    if turn["played_land"]:
        return "played a land"
    if turn.get("cut_short") or "lands_it_could_have_played" not in turn:
        return "no land played"   # in a turn that never ran its course, or never came to a moment a land could be played
    held = turn["lands_it_could_have_played"]
    return f"NO LAND PLAYED with {_listed(held)} in hand" if held else "no land to play (none in hand)"


def _held(turn: dict) -> list[str]:
    """What the cards it held as its main phase began and did not cast came to, a kind at a time."""
    kinds = {verdict: [name for name, found in turn.get("in_hand", {}).items() if found == verdict] for verdict in VERDICTS if verdict != "cast"}
    return [f"{VERDICTS[verdict]}: {_listed(cards)}" for verdict, cards in kinds.items() if cards]


def _attacked(turn: dict) -> str:
    blockers = ", ".join(f"{name} {n}" for name, n in turn["untapped_blockers"].items())
    told = f"could attack with {len(turn['could_attack'] or [])}, attacked with {turn['attacked_with']}" + (f" (untapped blockers: {blockers})" if turn["could_attack"] else "")
    if turn.get("open_attacks"):
        told += "; open attacks: " + _AND.join(f"{attack['attacker']} at {' or '.join(attack['at'])}" for attack in turn["open_attacks"]) \
            + (f"; stayed home: {_listed(turn['stayed_home'])}" if turn.get("stayed_home") else "")
    return told


def _left(turn: dict) -> str:
    """How a turn that ran its course was left: the mana untapped, and what of its hand that mana would still have paid for."""
    return (f"ended with {turn['untapped_sources']} mana source(s) untapped" + (f" and {turn['mana_floating']} mana floating" if turn.get("mana_floating") else "")
            + (f" and could still have cast {_listed(turn['castable_left'])}" if turn.get("castable_left") else "")
            + (f" (held at instant speed: {_listed(turn['castable_left_at_instant_speed'])})" if turn.get("castable_left_at_instant_speed") else "")
            + (f" (the mana for {_listed(turn['castable_given_a_target'])}, which asks for a target the journal cannot show was there)"
               if turn.get("castable_given_a_target") else "")
            + (f" (the mana alone for {_listed(turn['castable_by_mana_alone'])}, whose additional cost the table cannot check)"
               if turn.get("castable_by_mana_alone") else ""))


def _turn(turn: dict) -> list[str]:
    """One turn: a line for how it began, then a short line for each thing told of it, so that a turn is read at a glance.
    The last says which of the counts below the turn is in (`MEASURES`), where it is in any."""
    held = _held(turn)
    lines = [f"  round {turn['round']} (table turn {turn['turn']}): {turn['life']} life, {turn['hand']} in hand, {turn['lands']} land(s) and {turn['other_sources']} other mana "
             "source(s) as it began",
             f"      {_land_drop(turn)}; cast {_listed(turn['cast']) or 'nothing'}",
             *(f"      {'held, ' if index == 0 else '      '}{told}" for index, told in enumerate(held)),
             f"      {_attacked(turn)}"]
    if "creatures_left_untapped" in turn and (turn["attacked_with"] or turn.get("life_lost_before_next_turn")):
        lines.append(f"      left {turn['creatures_left_untapped']} creature(s) untapped and lost {turn.get('life_lost_before_next_turn', 0)} life before its next turn")
    lines += [f"      {turn['cut_short']}"] if turn.get("cut_short") else []
    lines += [f"      {_left(turn)}"] if "untapped_sources" in turn else []
    counted = [m.words for m in MEASURES.values() if m.marked and m.could(turn) and m.shows(turn)]
    return lines + ([f"      >> counted below: {_AND.join(counted)}"] if counted else [])


def render_pilot(record: dict, seat: int, *, mark: bool = True) -> str:
    """One seat's piloting, as the numbers have it: the hand it kept, a few short lines for each of its turns, and the
    counts over them, each with what it is out of. `mark` False leaves out the line that says a game is void, for a
    caller that has said it once already."""
    row = record["seats"][seat]
    kept, totals = row["kept"], row["totals"]
    lines = [*(said(record.get("void")) if mark else []),
             f"How {row['name']} was piloted (computed from the journal; told, not judged).",
             "  An open attack is a creature with power that could attack and a player with no untapped creature able to block it. Cards are listed with ; between them."]
    if kept:
        lines += [f"  opening hand kept after {kept['mulligans']} mulligan(s): {kept['lands']} land(s), {len(kept['mana_rocks'])} mana rock(s), "
                  f"{len(kept['plays_costing_two_or_less'])} play(s) costing two or less", f"      {_listed(kept['cards'])}"]
    for turn in row["turns"]:
        lines += _turn(turn)
    if row["left"]:
        lines.append(f"  left the game in round {row['left']['round']} (table turn {row['left']['turn']}" + (f", {row['left']['on_the_turn_of']}'s turn)" if row["left"]["on_the_turn_of"] else ")"))
    open_turns = (row.get("counted") or {}).get("no_attack", {}).get("of")
    lines += [f"  in all: {totals['turns']} turns",
              f"      in the first {LAND_DROP_ROUNDS}: {totals['land_drops_missed_with_a_land_in_hand']} land drop(s) missed with a land in hand, "
              f"{totals['turns_with_no_land_to_play']} turn(s) with no land to play",
              f"      {totals['turns_ended_with_a_castable_card_and_the_mana_for_it']} turn(s) ended with a castable card, the mana for it and no instant to hold it for "
              f"({totals['turns_ended_holding_mana_for_an_instant']} more with mana open beside an instant)",
              "      " + (f"of {open_turns} turn(s) it had an open attack: " if open_turns is not None else "")
              + f"{totals['turns_with_attackers_and_no_attack']} turn(s) with an open attack and no attack declared, "
              f"{totals['turns_with_attackers_held_back_from_a_player_without_blockers']} turn(s) a creature with an open attack stayed home",
              f"      {totals['turns_ended_with_creatures_but_none_untapped']} turn(s) it attacked and left no creature untapped, losing {totals['life_lost_after_such_turns']} life "
              "in all before its next turns"]
    could, tempo = (row.get("counted") or {}).get("attacked", {}).get("of"), row.get("tempo")
    if could is not None:
        lines.append(f"      it attacked on {totals['turns_it_attacked']} of the {could} turn(s) it had a creature that could")
    if tempo is not None:  # a journal that says what happened as well as what was called
        lines.append(f"      over the game it cast {tempo['spells_cast']} spell(s), and its cards took {tempo['life_taken_in_combat']} life off other players in combat "
                     f"and {tempo['life_taken_otherwise']} otherwise")
    return "\n".join(lines)


def render_pilots(record: dict, seats: list[int]) -> str:
    """Several seats of one game, one after another; that the game is void is said once, before the first."""
    return "\n\n".join(["\n".join(said(record.get("void"))), *(render_pilot(record, seat, mark=False) for seat in seats)]).strip()
