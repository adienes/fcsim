"""How each seat was piloted, measured from the journal.

A deck that loses has not shown that it is weak: it may have been played badly. The rubric says how
a game went and the card record what became of each card; neither says whether the pilot kept a
hand it should have sent back, left mana unused beside cards it could have cast, or held creatures
back from a player with no blockers. Those are facts the journal holds, and nobody has to guess at
them: what a seat kept, and on each of its own turns what mana it had, whether it played a land and
whether it held one, what it could pay for of what it held, what it left untapped, and what could
have attacked against what stood in the way.

Everything is asked of the table, so that the record counts as the table counts. Mana is what
`Table.mana_ready` says is ready, and "could pay for" is `Table.affordable`: a payment plan over the
sources left untapped and, for a card with an additional cost, a way of paying it on the board.
Whether a creature can attack, and whether another can block it, are the table's own answers too
(`mechanics.attack_problem`, `mechanics.block_problem`). Only events that stand are read: a line of
play a rewind took back happened to nobody (`GameDirectory.replay`).

Two of the measures need a word each.

An open attack is the one attack the record can call worth making without judging a combat: a creature
with power above zero that could be declared as an attacker, and a living opponent none of whose
untapped creatures could block it. A creature with no power, one that is tapped or arrived this turn,
and one that every opponent has a blocker for are none: whether to send those is the pilot's
judgement, and no count is made of it. The board is read as it stood when attackers were declared,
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
could be played (`status.land_drop_open`): three of four such lines were a land drawn in the end
step. A card is left with the mana for it if the table would take payment for it as the turn's last
event finds its mana, which leaves out a creature that arrived that turn and cannot tap yet, and if
it was in hand before the turn's second main phase was over, which leaves out what an end step
drew. A spell with X in its cost is asked about at X = 1: at X = 0 the table takes payment for a
spell that does nothing. A card with no mana cost is asked about nowhere, since it has no cost to
pay (rule 202.1b), though the table calls it payable. A card that takes no mana is no mana left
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

from ..table import Table, costs, mana, mechanics
from .gamedir import GameDirectory
from .status import LAND_DROP_ROUNDS, Leavers, land_drop_open, lands_in_hand, round_of

# What a card held as the main phase began came to that turn, the best first: a turn gives a card the best of these it reached.
VERDICTS = {"cast": "cast that turn", "payable": "payable and not cast", "mana_alone": "payable by its mana, with an additional cost the table cannot check",
            "extra_cost": "the mana, and no way to pay its additional cost", "colours": "the mana in number, not in colours", "short": "too little mana"}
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
                                        lambda t: bool(t.get("castable_left_at_instant_speed") and t.get("untapped_sources")),
                                        "turns ended with mana open beside an instant", "turns"),
    "no_attack": Measure("turns_with_attackers_and_no_attack", _had_an_open_attack, lambda t: not t["attacked_with"],
                         "turns with an open attack and no attack declared", "turns it had an open attack"),
    "held_back": Measure("turns_with_attackers_held_back_from_a_player_without_blockers", _had_an_open_attack, lambda t: bool(t.get("stayed_home")),
                         "turns a creature with an open attack stayed home", "turns it had an open attack"),
    "all_in": Measure("turns_ended_with_creatures_but_none_untapped", lambda t: bool(t["attacked_with"]), lambda t: t.get("creatures_left_untapped") == 0,
                      "attacks that left it no untapped creature", "turns it attacked"),
}


def _creatures(game, seat: int) -> list:
    """The creatures `seat` has in play: by their type, and whatever lies face down, which is a creature while it does."""
    return [obj for obj in map(game.objects.get, game.battlefield)
            if obj.controller == seat and ("creature" in obj.type_line.lower() or obj.face_down) and not obj.phased_out]


def _attacks(table: Table, seat: int, names: list[str]) -> dict:
    """What `seat` could attack with as the table stands: the creatures the table would let it declare, each opponent's
    untapped creatures, and the open attacks (see the module), by the attacker's id."""
    game, lookup = table.game, table.card_lookup
    able = [obj for obj in _creatures(game, seat) if mechanics.attack_problem(game, obj, lookup) is None]
    facing = {other.index: [obj for obj in _creatures(game, other.index) if not obj.tapped] for other in game.seats if other.index != seat and other.status == "alive"}
    found = {}
    for obj in able:
        known = mechanics.stats(game, obj, lookup)
        unblocked = [names[other] for other, blockers in facing.items() if all(mechanics.block_problem(game, blocker, obj, lookup) for blocker in blockers)]
        if known and known["power"] > 0 and unblocked:
            found[obj.id] = {"attacker": obj.name, "at": unblocked}
    return {"could_attack": [obj.name for obj in able], "untapped_blockers": {names[other]: len(blockers) for other, blockers in facing.items()}, "open": found}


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


def _mana_for(told: dict) -> int:
    """How much mana a card takes at the least, by what the table was told of it: a symbol each, a Phyrexian one none,
    and each X counted as one, since a spell paid for at X = 0 does nothing."""
    cost = mana.parse_cost(told.get("mana_cost") or "")
    return (cost[0] + len(cost[1]) if cost else int(told.get("mana_value") or 0)) + str(told.get("mana_cost") or "").count("{X}")


def _payable(table: Table, seat: int, land) -> dict[str, str]:
    """Each nonland card `seat` could cast in the ordinary way now (its hand, its command zone), with what the table
    says of paying for it: one of `VERDICTS` but "cast". A card the table was told nothing of is left out, and so is
    one with no mana cost, which has no cost that can be paid."""
    game, lookup, me = table.game, table.card_lookup, table.game.seats[seat]
    offered = {entry["name"]: entry for entry in table.affordable(seat)}
    ready = sum(source["amount"] for source in table.mana_ready(seat))
    found: dict[str, str] = {}
    for obj in map(game.objects.get, [*me.hand, *me.command]):
        told = (lookup(obj.name) if lookup else None) or {}
        if not told.get("mana_cost") or land(obj):
            continue
        needs = _mana_for(told) + (2 * me.commander_casts.get(obj.name, 0) if obj.zone == "command" else 0)
        with_x = "{X}" in told["mana_cost"]   # the table offers it at X = 0, which is payment for nothing
        if obj.name in offered and (ready >= needs or not with_x):
            found[obj.name] = "mana_alone" if offered[obj.name].get("unchecked") else "payable"
            continue
        extra = costs.additional(game, seat, obj, told)
        found[obj.name] = "short" if ready < needs else "extra_cost" if extra and extra[0] == costs.UNMET else "colours"
    return found


def _better(verdict: str, other: str | None) -> str:
    order = list(VERDICTS)
    return verdict if other is None or order.index(verdict) < order.index(other) else other


def pilot_record(game_dir: str | Path) -> dict:
    """Per seat: the hand it kept, one row for each of its own turns, when it left, and totals over the turns.
    A turn's row is begun from the table as the turn began and closed from the table as the next turn began."""
    directory = GameDirectory.open(game_dir)
    config = directory.read("config.json")
    names = config.get("seats") or [seat["name"] for seat in config["table"]["seats"]]
    lookup = directory.card_lookup()
    printed = directory.read("cards.json") if (directory.path / "cards.json").is_file() else {}   # the cards as the game pinned them, text and all
    seats = [{"name": name, "kept": None, "turns": [], "left": None, "mana_costs": {}} for name in names]
    now: dict = {"turn": None, "row": None, "seat": None, "open": {}, "attackers": set(), "declared": False, "held": set(), "left": None}
    leavers = Leavers()

    def told(name: str) -> dict:
        return (lookup(name) if lookup else None) or {}

    def land(obj) -> bool:
        return "land" in obj.type_line.lower() or "Land" in told(obj.name).get("types", [])

    def quick(name: str) -> bool:
        return "Instant" in told(name).get("types", []) or "Flash" in told(name).get("keywords", [])

    def needs_a_target(name: str) -> bool:
        face = ((printed.get(name) or {}).get("faces") or [{}])[0]
        return asks_for_a_target(str(face.get("type_line") or ""), str(face.get("oracle_text") or ""))

    def close(table: Table, cut_short: str | None = None) -> None:
        """The turn is over and nothing of this seat's has untapped since: what it left unused. `cut_short` says why
        a turn never ran its course (the game ended or stopped in it, or its player left): such a turn says nothing of
        what was left undone, so nothing is told of what it left, and it is in none of the totals."""
        game, seat, row = table.game, now["seat"], now["row"]
        row["stayed_home"] = [attack["attacker"] for obj_id, attack in now["open"].items() if obj_id not in now["attackers"]]
        row["in_hand"] = {name: "cast" if name in row["cast"] else verdict for name, verdict in row.get("in_hand", {}).items()}
        cut_short = "it left the game during this turn" if game.seats[seat].status != "alive" else cut_short
        if cut_short:
            row["cut_short"] = cut_short
            return
        # What it could still have cast is what the table said it could pay for (`Table.affordable`) as the turn's last event found
        # its mana, of the cards it held while a main phase was still to be had and that take mana at all. A card whose additional
        # cost the table cannot check, and a spell that asks for a target, are each told apart and counted in nothing.
        left = now["left"] or {"sources": 0, "floating": 0, "payable": {}}
        castable = [name for name, verdict in left["payable"].items() if verdict == "payable" and name in now["held"] and _mana_for(told(name))]
        row["untapped_sources"], row["mana_floating"] = left["sources"], left["floating"]   # floating: mana an effect kept past the steps it was made in
        row["castable_left"] = [name for name in castable if not quick(name) and not needs_a_target(name)]
        row["castable_given_a_target"] = [name for name in castable if not quick(name) and needs_a_target(name)]
        row["castable_left_at_instant_speed"] = [name for name in castable if quick(name)]
        row["castable_by_mana_alone"] = [name for name, verdict in left["payable"].items() if verdict == "mana_alone" and name in now["held"]]
        row["hand_at_end"] = len(game.seats[seat].hand)
        row["creatures_left_untapped"] = sum(1 for obj in _creatures(game, seat) if not obj.tapped)  # what stands between it and three opponents
        row["life_at_end"] = game.seats[seat].life

    def begin(table: Table) -> dict:
        game, me = table.game, table.game.seats[table.game.turn.active]
        sources = _sources(table, me.index)
        return {"turn": game.turn.number, "round": round_of(game), "life": me.life, "hand": len(me.hand),
                "lands": sum(1 for obj in map(game.objects.get, game.battlefield) if obj.controller == me.index and land(obj)),
                "other_sources": sum(1 for obj in sources if not land(obj)),
                "played_land": False, "cast": [], "could_attack": None, "attacked_with": 0, "attacked": [], "untapped_blockers": {}, "open_attacks": []}

    def before(table: Table, event: dict) -> None:
        game = table.game
        if event["tool"] == "keep" and event["seat"] is not None:
            bottomed = set(event["args"].get("bottom") or [])
            hand = [game.objects[i] for i in game.seats[event["seat"]].hand if i not in bottomed]
            spells = [obj for obj in hand if not land(obj)]
            seats[event["seat"]]["kept"] = {
                "mulligans": game.seats[event["seat"]].mulligans, "cards": [obj.name for obj in hand], "lands": len(hand) - len(spells),
                "mana_rocks": [obj.name for obj in spells if told(obj.name).get("produces") and "Artifact" in told(obj.name).get("types", [])],
                # As the briefing counts it for the pilot deciding: anything of three mana or less that taps for mana, a rock or an elf.
                "cheap_mana": [obj.name for obj in spells if told(obj.name).get("produces") and told(obj.name).get("mana_value", 99) <= 3],
                "plays_costing_two_or_less": [obj.name for obj in spells if told(obj.name).get("mana_value", 99) <= 2]}
        leavers.see(game)
        if game.turn.number != now["turn"]:
            if now["row"] is not None:
                close(table)
            now.update(turn=game.turn.number, seat=game.turn.active, row=None, open={}, attackers=set(), declared=False, held=set(), left=None)
            me = game.seats[game.turn.active]
            again = next((t for t in seats[me.index]["turns"] if t["turn"] == game.turn.number), None)
            if again is not None:
                now["row"] = again  # a turn the game was rewound into goes on where its record stood
            elif game.turn.number >= 1 and me.status == "alive":
                now["row"] = begin(table)
                seats[me.index]["turns"].append(now["row"])
        row, seat, step = now["row"], now["seat"], game.turn.step
        if row is None:
            return
        mine = event["seat"] == seat
        if step in _BEFORE_ATTACKERS and not now["declared"]:
            # The board an attack is declared from: read again at each event, so that what stands is the board as attackers were
            # declared, or, in a turn whose player passed through combat, as the last thing happened before it.
            seen = _attacks(table, seat, names)
            now["open"] = seen.pop("open")
            row.update(seen, open_attacks=list(now["open"].values()))
        me, its_chance = game.seats[seat], step in ("main1", "main2") and game.control.kind == "priority" and game.control.seats == [seat]
        if step not in _NO_MAIN_PHASE_LEFT:   # what it held while a main phase was still to come, or under way
            now["held"] |= {game.objects[i].name for i in [*me.hand, *me.command]}
        if land_drop_open(game):     # the lands it held when it could have played one: the last such moment that it held any
            row["lands_it_could_have_played"] = lands_in_hand(game, seat, lookup) or row.get("lands_it_could_have_played", [])
        if its_chance or step in _AFTER_COMBAT or (step == "main1" and "in_hand" not in row):
            payable = _payable(table, seat, land)
            if step in ("main1", "main2"):
                # What it held as its main phase began, and the best the table said of paying for each while it could have cast it.
                row["in_hand"] = {name: _better(payable[name], verdict) if name in payable else verdict for name, verdict in row.get("in_hand", payable).items()}
                seats[seat]["mana_costs"] |= {name: told(name).get("mana_cost") or "" for name in row["in_hand"]}
            # How the turn is left: the last of these stands, the mana as the turn's last event in or after its second main phase found it.
            now["left"] = {"sources": len(_sources(table, seat)), "floating": len(game.seats[seat].pool), "payable": payable}
        if mine and event["tool"] == "play_land":
            row["played_land"] = True
        elif mine and event["tool"] == "cast" and event["args"].get("card") in game.objects:
            row["cast"].append(game.objects[event["args"]["card"]].name)
        elif mine and event["tool"] == "declare_attackers":
            attackers = [attack["attacker"] for attack in event["args"].get("attacks", [])]
            now["declared"] = True
            now["attackers"] |= set(attackers)
            row["attacked"] += [game.objects[i].name for i in attackers if i in game.objects]
            row["attacked_with"] += len(attackers)

    table = directory.replay(before)
    if now["row"] is not None:  # the last turn with an event in it: no later event closed it
        # A game stopped at its cap stops as the next turn begins, with nothing done in it: the turn before ran its course, and is counted.
        close(table, "the game ended on this turn" if table.game.control.kind == "over" else
              "the game was stopped during this turn" if table.game.turn.number == now["turn"] else None)
    leavers.see(table.game)  # whoever left during the last event
    for index, gone in leavers.out.items():
        seats[index]["left"] = {"turn": gone["turn"], "round": gone["round"], "on_the_turn_of": names[gone["active"]] if gone["active"] is not None else None}
    for index, seat in enumerate(seats):
        turns = seat["turns"]
        for turn, later in zip(turns, [*turns[1:], None], strict=True):  # what the table did to it before it next untapped
            after = later["life"] if later else table.game.seats[index].life
            if "life_at_end" in turn:
                turn["life_lost_before_next_turn"] = max(turn["life_at_end"] - after, 0)
        # Each count with the turns it is out of, and the same counts under the names the totals give them.
        seat["counted"] = {name: {"count": sum(1 for t in turns if m.could(t) and m.shows(t)), "of": sum(1 for t in turns if m.could(t))} for name, m in MEASURES.items()}
        seat["totals"] = {"turns": len(turns), **{m.total: seat["counted"][name]["count"] for name, m in MEASURES.items()},
                          "life_lost_after_such_turns": sum(t.get("life_lost_before_next_turn", 0) for t in turns if MEASURES["all_in"].could(t) and MEASURES["all_in"].shows(t))}
    return {"directory": str(directory.path), "seats": seats}


def _land_drop(turn: dict) -> str:
    if turn["played_land"]:
        return "played a land"
    if turn.get("cut_short") or "lands_it_could_have_played" not in turn:
        return "no land played"   # in a turn that never ran its course, or never came to a moment a land could be played
    held = turn["lands_it_could_have_played"]
    return f"NO LAND PLAYED with {', '.join(held)} in hand" if held else "no land to play (none in hand)"


def _held(turn: dict) -> str:
    """What the cards it held as its main phase began and did not cast came to, a kind at a time."""
    kinds = {verdict: [name for name, found in turn.get("in_hand", {}).items() if found == verdict] for verdict in VERDICTS if verdict != "cast"}
    return "; ".join(f"{VERDICTS[verdict]}: {', '.join(cards)}" for verdict, cards in kinds.items() if cards)


def _attacked(turn: dict) -> str:
    blockers = ", ".join(f"{name} {n}" for name, n in turn["untapped_blockers"].items())
    told = f"could attack with {len(turn['could_attack'] or [])}, attacked with {turn['attacked_with']}" + (f" (untapped blockers: {blockers})" if turn["could_attack"] else "")
    if turn.get("open_attacks"):
        told += "; open attacks: " + ", ".join(f"{attack['attacker']} at {' or '.join(attack['at'])}" for attack in turn["open_attacks"]) \
            + (f"; stayed home: {', '.join(turn['stayed_home'])}" if turn.get("stayed_home") else "")
    return told


def render_pilot(record: dict, seat: int) -> str:
    """One seat's piloting, as the numbers have it."""
    row = record["seats"][seat]
    kept, totals = row["kept"], row["totals"]
    lines = [f"How {row['name']} was piloted (computed from the journal; told, not judged). An open attack is a creature with power that could attack and a player "
             "with no untapped creature able to block it."]
    if kept:
        lines.append(f"  opening hand kept after {kept['mulligans']} mulligan(s): {kept['lands']} land(s), {len(kept['mana_rocks'])} mana rock(s), "
                     f"{len(kept['plays_costing_two_or_less'])} play(s) costing two or less: {', '.join(kept['cards'])}")
    for t in row["turns"]:
        lines.append(f"  round {t['round']} (table turn {t['turn']}): {t['life']} life, {t['hand']} in hand, {t['lands']} land(s) and {t['other_sources']} other mana "
                     f"source(s) as it began; {_land_drop(t)}; cast {', '.join(t['cast']) or 'nothing'}"
                     + (f"; of what it held as its main phase began and did not cast: {_held(t)}" if _held(t) else "") + f"; {_attacked(t)}"
                     + (f"; left {t['creatures_left_untapped']} creature(s) untapped and lost {t.get('life_lost_before_next_turn', 0)} life before its next turn"
                        if "creatures_left_untapped" in t else "")
                     + (f"; {t['cut_short']}" if t.get("cut_short") else "")
                     + (f"; ended with {t['untapped_sources']} mana source(s) untapped" + (f" and {t['mana_floating']} mana floating" if t.get("mana_floating") else "")
                        if "untapped_sources" in t else "")
                     + (f" and could still have cast {', '.join(t['castable_left'])}" if t.get("castable_left") else "")
                     + (f" (held at instant speed: {', '.join(t['castable_left_at_instant_speed'])})" if t.get("castable_left_at_instant_speed") else "")
                     + (f" (the mana for {', '.join(t['castable_given_a_target'])}, which asks for a target the journal cannot show was there)"
                        if t.get("castable_given_a_target") else "")
                     + (f" (the mana alone for {', '.join(t['castable_by_mana_alone'])}, whose additional cost the table cannot check)"
                        if t.get("castable_by_mana_alone") else ""))
    if row["left"]:
        lines.append(f"  left the game in round {row['left']['round']} (table turn {row['left']['turn']}" + (f", {row['left']['on_the_turn_of']}'s turn)" if row["left"]["on_the_turn_of"] else ")"))
    open_turns = (row.get("counted") or {}).get("no_attack", {}).get("of")
    lines.append(f"  in all: {totals['turns']} turns; in the first {LAND_DROP_ROUNDS}, {totals['land_drops_missed_with_a_land_in_hand']} land drop(s) missed with a land in hand "
                 f"and {totals['turns_with_no_land_to_play']} turn(s) with no land to play; "
                 f"{totals['turns_ended_with_a_castable_card_and_the_mana_for_it']} turn(s) ended with a castable card, the mana for it and no instant to hold it for "
                 f"({totals['turns_ended_holding_mana_for_an_instant']} more with mana open beside an instant); "
                 + (f"of {open_turns} turn(s) it had an open attack, " if open_turns is not None else "")
                 + f"{totals['turns_with_attackers_and_no_attack']} turn(s) with an open attack and no attack declared and "
                 f"{totals['turns_with_attackers_held_back_from_a_player_without_blockers']} turn(s) a creature with an open attack stayed home; "
                 f"{totals['turns_ended_with_creatures_but_none_untapped']} turn(s) it attacked and left no creature untapped, losing {totals['life_lost_after_such_turns']} life "
                 "in all before its next turns")
    return "\n".join(lines)
