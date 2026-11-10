"""`fcsim report`: several games side by side. Every number carries its sample size, because
four games of Commander are a small sample and one is an anecdote (PLAN.md §11.2).

How the decks were piloted is counted here too, from each game's pilot record: the hands kept, by their lands and cheap
mana, and each of the record's counts (`pilotlog.MEASURES`) with what it is out of and the games it came from. It costs
no model and no new game, so it is the cheap measure of a change to the pilots: `compare` puts two sets of games side
by side, as counts, and says how many seat-games stand behind each side. No test of significance is made of them.

Each card a deck's pilot saw is counted over all the games twice. `cards` has the card record's counts: seen, played,
held. `held` has, from the pilot record, the seat's own turns that began with the card in hand and what each came to
(`pilotlog.VERDICTS`): cast, payable and passed over, too little mana, or the mana in number and not in colours. The
last is said for every deck, since a card held for want of a colour is a fault of the mana and reads everywhere else
as a card nobody cast.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from .cardlog import card_record
from .pilotlog import MEASURES, VERDICTS, pilot_record
from .rubric import measure
from .status import LAND_DROP_ROUNDS, status
from .void import in_a_row
from .void import read as read_void

# The hands a seat kept, by what the general guide says of them: each kept hand is in exactly one group.
HANDS = (("one land or none", lambda k: k["lands"] <= 1),
         ("two lands, no cheap mana", lambda k: k["lands"] == 2 and not k["cheap_mana"]),
         ("two lands and cheap mana", lambda k: k["lands"] == 2 and bool(k["cheap_mana"])),
         ("three or four lands", lambda k: 3 <= k["lands"] <= 4),
         ("five lands or more", lambda k: k["lands"] >= 5))
_THIN = ("one land or none", "two lands, no cheap mana")   # a seven kept on these is a thin keep


def _number(game: str) -> str:
    """What a game is called in a row: the number its directory ends with, or the whole name of a directory that ends with none."""
    tail = game.rsplit("_", 1)[-1]
    return tail if tail.isdigit() else game


def _named(game: str) -> str:
    """A game's number and its directory, for the list of games; a directory with no number is its own name."""
    return f"{_number(game):<6}{game[:60]:<60}" if _number(game) != game else f"{game[:66]:<66}"


def _blank() -> dict:
    return {"games": 0, "from": [], "mulligans": 0, "hands": [], "thin_keeps": 0, **dict.fromkeys(MEASURES, 0), "of": dict.fromkeys(MEASURES, 0),
            "where": {name: {} for name in MEASURES}, "life_lost_after_all_in": 0}


def _held() -> dict:
    """One card of one deck: its cost, the seat's own turns that began with it in hand, and how many came to each verdict."""
    return {"mana_cost": "", "turns": 0, **dict.fromkeys(VERDICTS, 0)}


def _add(into: dict, game: str, seat: dict) -> None:
    """One seat of one game, added to its deck's piloting."""
    kept = seat["kept"]
    into["games"] += 1
    into["from"].append(game)
    if kept:
        group = next(label for label, fits in HANDS if fits(kept))
        into["mulligans"] += kept["mulligans"]
        into["hands"].append({"game": game, "group": group, "lands": kept["lands"], "cheap_mana": len(kept["cheap_mana"]), "cards": len(kept["cards"]),
                              "mulligans": kept["mulligans"]})
        into["thin_keeps"] += len(kept["cards"]) >= 7 and group in _THIN
    for name, counted in seat["counted"].items():
        into[name] += counted["count"]
        into["of"][name] += counted["of"]
        if counted["count"]:
            into["where"][name][game] = counted["count"]
    into["life_lost_after_all_in"] += seat["totals"]["life_lost_after_such_turns"]


def pooled(pilots: dict) -> dict:
    """Every deck's piloting as one: what a set of games shows of its pilots, whatever they flew."""
    whole = _blank()
    for deck in pilots.values():
        whole["games"] += deck["games"]
        whole["from"] = list(dict.fromkeys(whole["from"] + deck["from"]))
        whole["hands"] += deck["hands"]
        for key in ("mulligans", "thin_keeps", "life_lost_after_all_in", *MEASURES):
            whole[key] += deck[key]
        for name in MEASURES:
            whole["of"][name] += deck["of"][name]
            for game, count in deck["where"][name].items():
                whole["where"][name][game] = whole["where"][name].get(game, 0) + count
    return whole


def aggregate(game_dirs: list[str | Path]) -> dict:
    """Several games added up. A game marked void as a whole (`play.void`) is in `void` and in nothing else. A game void
    from an event is added up as the game that stopped there, which is what each record read of it: no winner, no
    elimination after the event, its turns up to it; its row says so (`void`)."""
    games, decks, cards, held, unread, pilots, voided = [], {}, {}, {}, [], {}, []
    for game_dir in game_dirs:
        try:
            mark = read_void(game_dir)
            if mark is not None and mark["from"] is None:
                voided.append({"directory": Path(game_dir).name, "void": mark})
                continue
            scored, seen, piloted = measure(game_dir), card_record(game_dir), pilot_record(game_dir)
        except Exception as error:  # noqa: BLE001 - one journal that does not replay must not cost the report of the others
            unread.append({"directory": Path(game_dir).name, "error": f"{type(error).__name__}: {error}"[:300]})
            continue
        verdicts = {s["measure"]: s["verdict"] for s in scored["scores"]}
        name = Path(scored["directory"]).name
        games.append({"directory": name, "rounds": scored["rounds"], "over": scored["over"], "void": mark,
                      "winner": scored["winner"], "verdicts": verdicts, "pace": _pace(game_dir)})
        for index, seat in enumerate(scored["seats"]):
            deck = decks.setdefault(seat["name"], {"games": 0, "wins": 0, "turns": 0, "idle_turns": 0, "spells": 0, "damage_to_players": 0,
                                                   "aimed_at_others": 0, "responses": 0, "left_in_rounds": []})
            deck["games"] += 1
            deck["wins"] += scored["winner"] == seat["name"]
            for key in ("turns", "idle_turns", "spells", "damage_to_players", "aimed_at_others", "responses"):
                deck[key] += seat[key]
            if seat["left_in_round"]:
                deck["left_in_rounds"].append(seat["left_in_round"])
            flown = piloted["seats"][index]
            _add(pilots.setdefault(seat["name"], _blank()), name, flown)
            for row in seen["seats"][index]["cards"]:
                card = cards.setdefault(seat["name"], {}).setdefault(row["name"], {"seen": 0, "played": 0, "rounds_held": 0, "stuck_at_end": 0})
                card["seen"] += 1
                card["played"] += row["played_round"] is not None
                card["rounds_held"] += row["rounds_in_hand"]
                card["stuck_at_end"] += row["ended_in"] == "hand" and row["rounds_in_hand"] >= 2
            for turn in flown["turns"]:   # a turn the game ended or stopped in says nothing of what was not cast in it
                for in_hand, verdict in ({} if turn.get("cut_short") else turn.get("in_hand", {})).items():
                    card = held.setdefault(seat["name"], {}).setdefault(in_hand, _held())
                    card["turns"] += 1
                    card[verdict] += 1
                    card["mana_cost"] = flown["mana_costs"].get(in_hand, "")
    tally = {measure_: dict(Counter(g["verdicts"].get(measure_, "-") for g in games)) for measure_ in
             ("length", "participation", "interaction", "threat rotation", "turn weight", "ending")}
    return {"games": games, "decks": decks, "cards": cards, "held": held, "verdicts": tally, "unread": unread, "pilots": pilots, "void": voided}


def compare(game_dirs: list[str | Path], against: list[str | Path]) -> dict:
    """Two sets of games, each reported as `aggregate` reports it: the games played after a change, and those before."""
    return {"a": aggregate(game_dirs), "b": aggregate(against)}


def _pace(game_dir: str | Path) -> dict:
    """What a game cost in the models' own time, which games played side by side do not share the
    way they share the clock on the wall: a batch's games are compared by this, not by when they ended."""
    told = status(game_dir)
    time, turns = told["time"], max(told["run"]["table_turn"], 1)   # the whole run's turns under the whole run's seconds, whatever of it is believed
    seconds = sum(time[key] for key in ("wake_seconds", "audit_seconds", "refresh_seconds", "ruling_seconds", "triage_seconds", "talk_seconds"))
    return {"table_turns": turns, "model_seconds": seconds, "seconds_per_turn": round(seconds / turns), "wakes_per_turn": round(time["wakes"] / turns, 1),
            "audits": time["audits"], "findings": len(told["findings"]), "rulings": time["rulings"]}


def _came_from(where: dict) -> str:
    return ", ".join(_number(game) + (f" x{count}" if count > 1 else "") for game, count in where.items())


def _counts(piloting: dict) -> list[tuple[str, int, str, str]]:
    """A deck's piloting (or a set's, pooled) as rows: what is counted, the count, what it is out of, and the games it is from."""
    hands = piloting["hands"]
    rows = [("mulligans taken", piloting["mulligans"], f"in {len(hands)} hand(s) kept", _came_from(Counter(h["game"] for h in hands for _ in range(h["mulligans"]))))]
    for label, _ in HANDS:
        here = [h for h in hands if h["group"] == label]
        rows.append((f"kept: {label}", len(here), f"of {len(hands)}", _came_from(Counter(h["game"] for h in here))))
    rows += [(m.words, piloting[name], f"of {piloting['of'][name]} {m.of}", _came_from(piloting["where"][name])) for name, m in MEASURES.items()]
    return [*rows, ("life lost before its next turn after such attacks", piloting["life_lost_after_all_in"], "", "")]


def _piloting(pilots: dict) -> list[str]:
    lines = ["", "PILOTING  what was played, not what was in the list, from each game's pilot record (`fcsim pilot GAME` has the turns). Each count says what it is",
             f"          out of and, in brackets, the games it is from. A land drop is counted in a seat's first {LAND_DROP_ROUNDS} turns, and missed with a land in hand while one",
             "          could be played; a card is left castable if it was in hand while a main phase remained, takes mana, asks for no target, and the table would",
             "          take payment for it as the turn's last event found its mana; cheap mana is anything of three mana or less that taps for mana; an open attack is",
             "          a creature with power that could attack and a player with no untapped creature able to block it. They are told, not judged: mana held",
             "          for an instant is a decision, and so is keeping a creature home."]
    for name, deck in pilots.items():
        lines.append(f"  {name}: {deck['games']} seat-game(s) ({', '.join(_number(g) for g in deck['from'])})")
        lines += [f"    {count:>3} {of:<34} {words}" + (f"  [{where}]" if where else "") for words, count, of, where in _counts(deck) if count]
    return lines


def _wanting_a_colour(decks: dict, held: dict, most: int = 5) -> list[str]:
    """For each deck, the cards it most often held on its own turn with the mana for them in number and not in colours."""
    lines = ["", "COLOURS   of a deck's own turns that began with a card in hand (turns the game ended or stopped in aside), those on which it had the mana for the card",
             f"          in number at some point of its main phases and never in colours: the {most} cards it happened to most. `--deck NAME` has every card."]
    for name in decks:
        worst = sorted(((card, c) for card, c in held.get(name, {}).items() if c["colours"]), key=lambda row: (-row[1]["colours"], row[0]))[:most]
        lines.append(f"  {name}: " + ("; ".join(f"{card} {c['mana_cost']} {c['colours']} of {c['turns']} turns" for card, c in worst) or "no card"))
    return lines


def _cards(name: str, seen: dict, held: dict) -> list[str]:
    """Every card one deck's pilot saw, a row each: what the card record counted of it, then what the pilot record did."""
    rows = {card: {**_held(), **held.get(card, {}), **counted} for card, counted in seen.items()}
    width = max(map(len, rows), default=4)
    lines = ["", f"CARDS {name} saw. seen: the games it came to hand in, or was exiled face up from the library; played: the games it was played in; held: rounds in hand,",
             "      in all; STUCK: in hand at the end after two rounds or more. Then its own turns that began with the card in hand, turns the game ended or stopped in",
             "      aside, and what each came to: cast that turn; payable at some point of its main phases and not cast; too little mana; the mana in number, not in colours.",
             f"  {'card':<{width}}  {'cost':<16}seen  played  held   turns  cast  payable  short  colours"]
    for card, c in sorted(rows.items(), key=lambda row: (-row[1]["stuck_at_end"], -row[1]["rounds_held"], row[0])):
        other = [f"{c[verdict]} {VERDICTS[verdict]}" for verdict in VERDICTS if verdict not in ("cast", "payable", "short", "colours") and c[verdict]]
        lines.append(f"  {card:<{width}}  {c['mana_cost']:<16}{c['seen']:>4}{c['played']:>8}{c['rounds_held']:>6}{c['turns']:>8}{c['cast']:>6}{c['payable']:>9}{c['short']:>7}"
                     f"{c['colours']:>9}" + ("  STUCK" * (c["stuck_at_end"] > 0)) + (f"  (and {'; '.join(other)})" if other else ""))
    return lines


def _ended(game: dict) -> str:
    """How a game's row says it ended: who won, or that it is unfinished, and for a game void from an event, that."""
    return (f"won by {game['winner']}" if game["winner"] else "unfinished") + (f"  {in_a_row(game['void'])}: counted as the game that stopped there" if game.get("void") else "")


def _left_out(report: dict, indent: str = "  ") -> list[str]:
    """The games given that are in no number: those marked void as a whole, and those that could not be read."""
    void = [f"{indent}{_number(g['directory'])}  VOID and is in none of the numbers below: {g['void']['because']} (marked by {g['void']['by']}, {g['void']['at']})" for g in report.get("void", [])]
    return void + [f"{indent}{_number(g['directory'])}  COULD NOT BE READ and is in none of the numbers below: {g['error']}" for g in report.get("unread", [])]


def render(report: dict, *, deck: str | None = None) -> str:
    n = len(report["games"])
    lines = [f"{n} game(s). With so few, read these as observations, not rates.", "",
             "GAMES"] + [f"  {_named(g['directory'])}  {g['rounds']:>2} rounds  {_ended(g)}" for g in report["games"]]
    lines += _left_out(report)
    wide = max([len(_number(g["directory"])) for g in report["games"]] + [5]) + 2
    lines += ["", "PACE    in the models' own seconds, so games played side by side compare",
              f"  {'game':<{wide}}table turns  seconds a turn  wakes a turn  audits  findings  rulings"]
    lines += [f"  {_number(g['directory']):<{wide}}{p['table_turns']:>11}{p['seconds_per_turn']:>16}{p['wakes_per_turn']:>14}{p['audits']:>8}{p['findings']:>10}{p['rulings']:>9}"
              for g in report["games"] for p in [g["pace"]]]
    lines += ["", "RUBRIC  how many games got each verdict"]
    lines += [f"  {measure_:<17}" + "  ".join(f"{verdict} {count}" for verdict, count in sorted(row.items())) for measure_, row in report["verdicts"].items()]
    wide = max(map(len, report["decks"]), default=0) + 2   # the heads stand over their columns, and a long name pushes its row no further than the others
    lines += ["", f"{'DECKS':<{wide + 2}}games  wins  turns  idle  spells  damage to players  aimed at others  at instant speed  left in round"]
    lines += [f"  {name:<{wide}}{d['games']:>5}{d['wins']:>6}{d['turns']:>7}{d['idle_turns']:>6}{d['spells']:>8}{d['damage_to_players']:>19}"
              f"{d['aimed_at_others']:>17}{d['responses']:>18}  {', '.join(map(str, d['left_in_rounds'])) or '-'}" for name, d in report["decks"].items()]
    lines += _piloting(report.get("pilots", {})) + _wanting_a_colour(report["decks"], report.get("held", {}))
    for name, rows in report["cards"].items():
        if deck is not None and deck.casefold() in name.casefold():
            lines += _cards(name, rows, report.get("held", {}).get(name, {}))
    return "\n".join(lines)


def render_against(both: dict) -> str:
    """Two sets of games side by side: the games of each, then how they were piloted, count for count."""
    a, b = both["a"], both["b"]
    sides = {"A": a, "B": b}
    lines = []
    for label, side in sides.items():
        seats = sum(deck["games"] for deck in side["pilots"].values())
        lines.append(f"{label}: {len(side['games'])} game(s), {seats} seat-game(s): " + ", ".join(
            f"{_number(g['directory'])} ({g['rounds']} rounds, " + (f"won by {g['winner']}" if g["winner"] else "unfinished")
            + (f", {in_a_row(g['void'])}" if g.get("void") else "") + ")" for g in side["games"]))
        lines += _left_out(side, "   ")
    seats = [sum(deck["games"] for deck in side["pilots"].values()) for side in (a, b)]
    lines += ["", f"PILOTING, A against B. These are counts, each with what it is out of, from {seats[0]} seat-game(s) against {seats[1]}. Nothing here tests whether a",
              "difference is real: with samples this size a difference of a few is what the draws alone produce. Read them as what happened, and",
              "look at the turns behind any that matter (`fcsim pilot GAME`).", ""]

    def table(first: dict, second: dict, indent: str, everything: bool) -> list[str]:
        rows = [(left, right) for left, right in zip(_counts(first), _counts(second), strict=True) if everything or left[1] or right[1]]
        return [f"{indent}{left[0]:<{84 - len(indent)}}{f'{left[1]} {left[2]}':<46}{right[1]} {right[2]}" for left, right in rows]
    lines += [f"  {'':<82}{'A':<46}B", *table(pooled(a["pilots"]), pooled(b["pilots"]), "  ", True)]
    shared = [name for name in a["pilots"] if name in b["pilots"]]
    for name in shared:
        lines += ["", f"  {name}: {a['pilots'][name]['games']} seat-game(s) in A, {b['pilots'][name]['games']} in B", *table(a["pilots"][name], b["pilots"][name], "    ", False)]
    if not shared:
        lines += ["", "  No deck played in both sets: the two are compared as wholes only."]
    return "\n".join(lines)
