"""How each seat was piloted, measured from the journal.

A deck that loses has not shown that it is weak: it may have been played badly. The rubric says how
a game went and the card record what became of each card; neither says whether the pilot kept a
hand it should have sent back, left mana unused beside cards it could have cast, or held creatures
back from a player with no blockers. Those are facts the journal holds, and nobody has to guess at
them: what a seat kept, and on each of its own turns what mana it had, whether it played a land and
whether it held one, what it left untapped, what it could still have cast, and what could have
attacked against what stood in the way.

Mana is counted as the table counts it: a source is a permanent the card data says taps for mana,
for what the tap nets (`Card.tap_source`), and "could still have cast" is the table's own answer
(`Table.affordable`): a payment plan over the sources left untapped and, for a card with an
additional cost, a way of paying it on the board. Only events that stand are read: a line
of play a rewind took back happened to nobody (`GameDirectory.replay`).

They are told, not judged. Holding up an instant is a decision, and so is not attacking into four
first strikers: the record gives the numbers, and the lesson learner and the reviewer weigh them.
"""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

from ..table import Table, mana, mechanics
from .gamedir import GameDirectory
from .status import LAND_DROP_ROUNDS, Leavers, lands_in_hand, round_of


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
    return _whole(turn) and turn["round"] <= LAND_DROP_ROUNDS and "lands_in_hand_at_end" in turn


def _had_attackers(turn: dict) -> bool:
    return bool(turn["could_attack"])


# No land played is a misplay only with a land in hand; with none it is the draw, and no fault of the pilot. Mana left open
# beside an instant is how interaction is held up; with nothing at instant speed in hand it is mana unspent.
MEASURES = {
    "land_drops_missed": Measure("land_drops_missed_with_a_land_in_hand", _early, lambda t: not t["played_land"] and bool(t["lands_in_hand_at_end"]),
                                 "land drops missed with a land in hand", f"turns in a seat's first {LAND_DROP_ROUNDS}"),
    "no_land_to_play": Measure("turns_with_no_land_to_play", _early, lambda t: not t["played_land"] and not t["lands_in_hand_at_end"],
                               "turns with no land in hand to play (the draw, not the pilot)", f"turns in a seat's first {LAND_DROP_ROUNDS}"),
    "castable_left": Measure("turns_ended_with_a_castable_card_and_the_mana_for_it", _whole,
                             lambda t: bool(t.get("castable_left")) and not t.get("castable_left_at_instant_speed"),
                             "turns ended with a castable card, the mana for it and no instant to hold it for", "turns"),
    "mana_held_for_an_instant": Measure("turns_ended_holding_mana_for_an_instant", _whole,
                                        lambda t: bool(t.get("castable_left_at_instant_speed") and t.get("untapped_sources")),
                                        "turns ended with mana open beside an instant", "turns"),
    "no_attack": Measure("turns_with_attackers_and_no_attack", _had_attackers, lambda t: not t["attacked_with"],
                         "turns with attackers and no attack", "turns it had an attacker"),
    "held_back": Measure("turns_with_attackers_held_back_from_a_player_without_blockers", _had_attackers,
                         lambda t: len(t["could_attack"]) > t["attacked_with"] and any(n == 0 for n in t["untapped_blockers"].values()),
                         "turns attackers stayed home though some player had no untapped blocker", "turns it had an attacker"),
    "all_in": Measure("turns_ended_with_creatures_but_none_untapped", lambda t: bool(t["attacked_with"]), lambda t: t.get("creatures_left_untapped") == 0,
                      "attacks that left it no untapped creature", "turns it attacked"),
}


def pilot_record(game_dir: str | Path) -> dict:
    """Per seat: the hand it kept, one row for each of its own turns, when it left, and totals over the turns.
    A turn's row is begun from the table as the turn began and closed from the table as the next turn began."""
    directory = GameDirectory.open(game_dir)
    config = directory.read("config.json")
    names = config.get("seats") or [seat["name"] for seat in config["table"]["seats"]]
    lookup = directory.card_lookup()
    seats = [{"name": name, "kept": None, "turns": [], "left": None} for name in names]
    now: dict = {"turn": None, "row": None, "seat": None}
    leavers = Leavers()

    def told(name: str) -> dict:
        return (lookup(name) if lookup else None) or {}

    def land(obj) -> bool:
        return "land" in obj.type_line.lower() or "Land" in told(obj.name).get("types", [])

    def creature(obj) -> bool:
        return "creature" in obj.type_line.lower()

    def close(table: Table, cut_short: str | None = None) -> None:
        """The turn is over and nothing of this seat's has untapped since: what it left unused. `cut_short` says why
        the game's last turn never ran its course; what it left is told, and is in none of the totals."""
        game, seat, row = table.game, now["seat"], now["row"]
        if game.seats[seat].status != "alive":
            row["cut_short"] = "it left the game during this turn"
            return
        if cut_short:
            row["cut_short"] = cut_short
        row["lands_in_hand_at_end"] = lands_in_hand(game, seat, lookup)
        mine = [game.objects[i] for i in game.battlefield if game.objects[i].controller == seat]
        row["untapped_sources"] = sum(1 for obj in mine if not obj.tapped and mana.source(game, obj, lookup))
        # What it could have cast is what the table says it could (`Table.affordable`): the mana for it, and a way of paying an
        # additional cost where the card has one. A card with such a cost that the table cannot check is told apart, and counted in nothing.
        offered = table.affordable(seat)
        castable = [entry["name"] for entry in offered if not entry.get("unchecked")]
        quick = [name for name in castable if "Instant" in told(name).get("types", []) or "Flash" in told(name).get("keywords", [])]
        row["castable_left"], row["castable_left_at_instant_speed"] = [name for name in castable if name not in quick], quick
        row["castable_by_mana_alone"] = [entry["name"] for entry in offered if entry.get("unchecked")]
        row["hand_at_end"] = len(game.seats[seat].hand)
        row["creatures_left_untapped"] = sum(1 for obj in mine if creature(obj) and not obj.tapped)  # what stands between it and three opponents
        row["life_at_end"] = game.seats[seat].life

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
            now["turn"], now["seat"], now["row"] = game.turn.number, game.turn.active, None
            me = game.seats[game.turn.active]
            again = next((t for t in seats[me.index]["turns"] if t["turn"] == game.turn.number), None)
            if again is not None:
                now["row"] = again  # a turn the game was rewound into goes on where its record stood
            elif game.turn.number >= 1 and me.status == "alive":
                mine = [game.objects[i] for i in game.battlefield if game.objects[i].controller == me.index]
                now["row"] = {"turn": game.turn.number, "round": round_of(game), "life": me.life, "hand": len(me.hand),
                              "lands": sum(1 for obj in mine if land(obj)),
                              "other_sources": sum(1 for obj in mine if not land(obj) and mana.source(game, obj, lookup)),
                              "played_land": False, "cast": [], "could_attack": None, "attacked_with": 0, "untapped_blockers": {}}
                seats[me.index]["turns"].append(now["row"])
        row, seat = now["row"], now["seat"]
        if row is None:
            return
        if game.turn.step in ("begin_combat", "declare_attackers") and row["could_attack"] is None:
            mine = [game.objects[i] for i in game.battlefield if game.objects[i].controller == seat and creature(game.objects[i])]
            row["could_attack"] = [obj.name for obj in mine if mechanics.attack_problem(game, obj, lookup) is None]
            row["untapped_blockers"] = {names[other.index]: sum(1 for i in game.battlefield if game.objects[i].controller == other.index
                                                                and creature(game.objects[i]) and not game.objects[i].tapped)
                                        for other in game.seats if other.index != seat and other.status == "alive"}
        if event["seat"] == seat and event["tool"] == "play_land":
            row["played_land"] = True
        elif event["seat"] == seat and event["tool"] == "cast" and event["args"].get("card") in game.objects:
            row["cast"].append(game.objects[event["args"]["card"]].name)
        elif event["seat"] == seat and event["tool"] == "declare_attackers":
            row["attacked_with"] += len(event["args"].get("attacks", []))

    table = directory.replay(before)
    if now["row"] is not None and "untapped_sources" not in now["row"]:  # the last turn: no next turn began to close it
        close(table, "the game ended on this turn" if table.game.control.kind == "over" else "the game was stopped during this turn")
    leavers.see(table.game)  # whoever left during the last event
    for index, gone in leavers.out.items():
        seats[index]["left"] = {"turn": gone["turn"], "round": gone["round"], "on_the_turn_of": names[gone["active"]] if gone["active"] is not None else None}
    for index, seat in enumerate(seats):
        turns = seat["turns"]
        for turn, later in zip(turns, [*turns[1:], None], strict=True):  # what the table did to it before it next untapped
            after = later["life"] if later else table.game.seats[index].life
            if "life_at_end" in turn:
                turn["life_lost_before_next_turn"] = max(turn["life_at_end"] - after, 0)
        # Each count with the turns it is out of, and the same counts under the names the totals have always had.
        seat["counted"] = {name: {"count": sum(1 for t in turns if m.could(t) and m.shows(t)), "of": sum(1 for t in turns if m.could(t))} for name, m in MEASURES.items()}
        seat["totals"] = {"turns": len(turns), **{m.total: seat["counted"][name]["count"] for name, m in MEASURES.items()},
                          "life_lost_after_such_turns": sum(t.get("life_lost_before_next_turn", 0) for t in turns if MEASURES["all_in"].could(t) and MEASURES["all_in"].shows(t))}
    return {"directory": str(directory.path), "seats": seats}


def _land_drop(turn: dict) -> str:
    if turn["played_land"]:
        return "played a land"
    if "lands_in_hand_at_end" not in turn:
        return "no land played"
    held = turn["lands_in_hand_at_end"]
    return f"NO LAND PLAYED with {', '.join(held)} in hand" if held else "no land to play (none in hand)"


def render_pilot(record: dict, seat: int) -> str:
    """One seat's piloting, as the numbers have it."""
    row = record["seats"][seat]
    kept, totals = row["kept"], row["totals"]
    lines = [f"How {row['name']} was piloted (computed from the journal; told, not judged)"]
    if kept:
        lines.append(f"  opening hand kept after {kept['mulligans']} mulligan(s): {kept['lands']} land(s), {len(kept['mana_rocks'])} mana rock(s), "
                     f"{len(kept['plays_costing_two_or_less'])} play(s) costing two or less: {', '.join(kept['cards'])}")
    for t in row["turns"]:
        blockers = ", ".join(f"{name} {n}" for name, n in t["untapped_blockers"].items())
        lines.append(f"  round {t['round']} (table turn {t['turn']}): {t['life']} life, {t['hand']} in hand, {t['lands']} land(s) and {t['other_sources']} other mana "
                     f"source(s) as it began; {_land_drop(t)}; cast {', '.join(t['cast']) or 'nothing'}; "
                     f"could attack with {len(t['could_attack'] or [])}, attacked with {t['attacked_with']}" + (f" (untapped blockers: {blockers})" if t["could_attack"] else "")
                     + (f"; left {t['creatures_left_untapped']} creature(s) untapped and lost {t.get('life_lost_before_next_turn', 0)} life before its next turn"
                        if "creatures_left_untapped" in t else "")
                     + (f"; {t['cut_short']}" if t.get("cut_short") else "")
                     + (f"; ended with {t['untapped_sources']} mana source(s) untapped" if "untapped_sources" in t else "")
                     + (f" and could still have cast {', '.join(t['castable_left'])}" if t.get("castable_left") else "")
                     + (f" (held at instant speed: {', '.join(t['castable_left_at_instant_speed'])})" if t.get("castable_left_at_instant_speed") else "")
                     + (f" (the mana alone for {', '.join(t['castable_by_mana_alone'])}, whose additional cost the table cannot check)"
                        if t.get("castable_by_mana_alone") else ""))
    if row["left"]:
        lines.append(f"  left the game in round {row['left']['round']} (table turn {row['left']['turn']}" + (f", {row['left']['on_the_turn_of']}'s turn)" if row["left"]["on_the_turn_of"] else ")"))
    lines.append(f"  in all: {totals['turns']} turns; in the first {LAND_DROP_ROUNDS}, {totals['land_drops_missed_with_a_land_in_hand']} land drop(s) missed with a land in hand "
                 f"and {totals['turns_with_no_land_to_play']} turn(s) with no land to play; "
                 f"{totals['turns_ended_with_a_castable_card_and_the_mana_for_it']} turn(s) ended with a castable card, the mana for it and no instant to hold it for "
                 f"({totals['turns_ended_holding_mana_for_an_instant']} more with mana open beside an instant); "
                 f"{totals['turns_with_attackers_and_no_attack']} turn(s) with attackers and no attack; "
                 f"{totals['turns_with_attackers_held_back_from_a_player_without_blockers']} turn(s) when attackers stayed home though some player had no untapped blocker; "
                 f"{totals['turns_ended_with_creatures_but_none_untapped']} turn(s) it attacked and left no creature untapped, losing {totals['life_lost_after_such_turns']} life "
                 "in all before its next turns")
    return "\n".join(lines)
