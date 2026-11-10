"""`fcsim recap`: what happened in a game, from its journal alone and with no model.

Who won, or who stands where in a game that was stopped; each elimination in order, with what last hurt the player
who went and whose it was; the few biggest swings; each commander's casts; and what the directory records of the
clock, the cost and the audits. `log.md` tells the same game in three thousand lines and `fcsim summarize` asks a
model for it; this is one screen.

Everything is read from state, not from the wording of the log: the journal is walked once (`Table.moments`), and
each event that stands is told by what the table held before it and after it. What a thing was the doing of is the
journal's own to say: an event of a game played under rules version 15 or later holds what the table saw happen in
it, each with its cause (`facts`: the spell or ability that was resolving, by hand or by its script; the creature
that dealt combat damage; the spell or ability a player was paying for; a state-based action with its rule), what
the call itself was the doing of (`cause`), and a player's leaving with its reason (`_read`). An older journal holds none of that, and there the cause of an event is
worked out from the table as it stood (`_cause`): one cause for everything the event did, which is nearly always
right. Where neither names anything, the recap gives the log's own sentences for the event and attributes nothing.

It is one screen, and a line of it is a line: a swing made of several things is told a thing to a line, a quoted
reason is clipped, and cards are parted by a semicolon, since a card's name may have a comma of its own.
"""

from __future__ import annotations

from pathlib import Path

from ..agents import cost_summary
from ..table import Table
from ..table.model import NAMELESS
from ..table.state_based import RULES
from .findings import findings, held_against_play, undone
from .status import round_of
from .void import Believed, said

SWINGS = 3     # how many of each kind of swing are told
_CLIP = 80     # a quoted reason or ability in the rendered text; the JSON has it whole
_BRIEF = 44    # the same in the row of a swing, which may name several
_LISTED = 6    # how many names, or sources of one swing, a line lists before it says how many more there were
_WIDE = 170    # a line longer than this is folded where a list in it has a semicolon
_HURTS = {"life": "life", "poison": "poison counter(s)", "commander_damage": "commander damage"}   # what a player can lose a game to, counted


def _before(table: Table, event: dict) -> dict:
    """What is needed of the table as it stood when an event happened, copied: the replay goes on in place."""
    game, tool, args = table.game, event["tool"], event["args"]
    hits = [{"source": source.name, "controller": game.seats[source.controller].name, "commander": source.is_commander,
             "amount": int(hit.get("amount") or 0), "seat": hit.get("target", {}).get("seat")}
            for hit in (args.get("assignments") or [] if tool == "combat_damage" else []) if (source := game.objects.get(hit.get("source"))) is not None]
    card = game.objects.get(args.get("card")) if tool == "cast" and isinstance(args.get("card"), int) else None
    used = game.objects.get(args.get("source")) if tool == "activate" and isinstance(args.get("source"), int) else None
    return {
        "paid_for": card.name if card is not None else used.name if used is not None else None,
        "setup": game.control.kind == "setup",
        "at": {"n": event["n"], "turn": game.turn.number, "round": round_of(game), "on_the_turn_of": game.seats[game.turn.active].name},
        "seats": [{"alive": s.status == "alive", "life": s.life, "poison": s.counters.get("poison", 0),
                   "commander_damage": sum(s.commander_damage.values()), "empty_library": s.drew_from_empty} for s in game.seats],
        "zones": {obj.uid: obj.zone for obj in game.objects.values()},
        "field": {obj.uid: {"name": obj.name, "controller": game.seats[obj.controller].name, "owner": obj.owner} for obj in map(game.objects.get, game.battlefield)},
        "stack": {item.id: item for item in game.stack}, "resolving": game.resolution["item"] if game.resolution else None,
        "correcting": game.control.kind == "correction", "waiting": {t["id"] for t in game.pending_triggers},
        "losses": dict(table.pending_losses()), "hits": hits,
        "cast": {"name": card.name, "commander": card.is_commander, "owner": card.owner, "from": card.zone} if card is not None else None}


def _named(cause: dict | None, event: dict, names: list[str], asked_for: set[int], during: dict | None = None) -> dict:
    """What the journal says one thing an event did was the doing of (`table.triggers.doing`), in this module's terms.
    `key` is the same for everything one spell or ability did, however many calls its player took to carry it out.
    `during` is what the event was otherwise the doing of, a spell or ability resolving or a combat: a rule the table
    applied there is told as part of it (creatures dead of the damage a spell marked on them went to that spell)."""
    args, here = event["args"], {"key": f"event {event['n']}"}
    actor = names[event["seat"]] if event["seat"] is not None else None
    kind = (cause or {}).get("kind")
    if kind in ("spell", "activated", "triggered"):
        return {"kind": kind, "source": cause["source"], "controller": names[cause["controller"]], "text": cause.get("text", ""), "key": f"item {cause['item']}",
                "named": cause["source"] != NAMELESS, **({"x": cause["x"]} if "x" in cause else {}),
                **({"asked_for_by_the_auditor": True} if cause["item"] in asked_for else {})}
    if kind == "combat":
        return {"kind": "combat", **here}
    if kind == "cost":
        return {"kind": "payment", "controller": names[cause["controller"]], "source": cause["source"], "how": "casting" if cause["for"] == "spell" else "activating", **here}
    if kind == "correction":
        return {"kind": "correction", "controller": names[cause["controller"]], "text": str(args.get("because", "")), **here}
    if kind in ("state_based", "replacement"):
        return during or {"kind": "rule", "rule": cause["rule"], "key": f"event {event['n']}, rule {cause['rule']}"}
    if kind == "turn":
        return {"kind": "turn", "step": cause["step"], **here}
    # None is the call itself: a judge's patch, a player's act with its reason, or a call that names nothing.
    if event["tool"] == "patch":
        return {"kind": "judge", "text": str(args.get("because", "")), **here}
    if event["tool"] == "act":
        return {"kind": "act", "controller": actor, "text": str(args.get("because", "")), **here}
    return {"kind": "unnamed", "by": actor, "tool": event["tool"], "text": " ".join(event["public"]), **here}


def _read(event: dict, was: dict, after, names: list[str], asked_for: set[int]) -> tuple[list[dict], list[tuple[dict, dict]], dict[int, str | None]]:
    """An event that holds what the table saw happen in it (`facts`), read for what the recap tells: each hurt a player
    took ({"seat": its number, "life" | "poison" | "commander_damage": how much, "cause"}), one for each cause it was
    the doing of; each permanent that left the battlefield and is not back on it, with its cause; and the reason each
    player who left was given. Several abilities resolving in one call are told apart, which no reading of the table
    before and after could do."""
    facts = event["facts"]
    fought = next((fact["cause"] for fact in facts if (fact["cause"] or {}).get("kind") == "combat"), None)
    resolving = event.get("cause") if (event.get("cause") or {}).get("kind") in ("spell", "activated", "triggered") else None
    during = _named(resolving or fought, event, names, asked_for) if resolving or fought else None
    hurts: dict[tuple, dict] = {}
    hits = [{"source": fact["name"], "controller": names[fact["controller"]], "commander": bool((fact["cause"] or {}).get("commander")), "amount": int(fact.get("amount") or 0),
             "seat": fact["to_player"]} for fact in facts if fact["event"] == "damage" and fact.get("combat") and fact.get("to_player") is not None]
    for fact in facts:
        amount = int(fact.get("delta") or fact.get("amount") or 0)
        seat, what = (fact["controller"], "life") if fact["event"] == "life" and amount < 0 else \
            (fact["controller"], "poison") if fact["event"] == "counters" and fact.get("uid") is None and str(fact.get("kind")).lower() == "poison" and amount > 0 else \
            (fact["to_player"], "commander_damage") if fact["event"] == "damage" and fact.get("combat") and fact.get("to_player") is not None \
            and (fact["cause"] or {}).get("commander") else (None, None)
        if seat is None or not was["seats"][seat]["alive"]:
            continue
        cause = _named(fact["cause"], event, names, asked_for, during)
        hurt = hurts.setdefault((seat, cause["key"]), {"seat": seat, "cause": cause | ({"hits": [hit for hit in hits if hit["seat"] == seat]} if cause["kind"] == "combat" else {})})
        hurt[what] = hurt.get(what, 0) + abs(amount)
    # A permanent that left and is back (a blink) has not gone; the last time it left the battlefield in this event is what it went to.
    still = {after.objects[i].uid for i in after.battlefield}
    left = {fact["uid"]: fact for fact in facts if fact["event"] == "moved" and fact.get("from") == "battlefield" and fact.get("to") != "battlefield" and fact["uid"] not in still}
    gone = [(_named(fact["cause"], event, names, asked_for, during), {"name": fact["name"], "controller": names[fact["was_controller"]]}) for fact in left.values()]
    return list(hurts.values()), gone, {fact["controller"]: fact.get("reason") for fact in facts if fact["event"] == "left"}


def _cause(event: dict, was: dict, after, asked_for: set[int]) -> dict:
    """What an event of a journal from before the table said (`facts`) was the doing of, worked out from the table as it
    stood. `key` is the same for everything one spell or ability did, however many calls its player took to carry it out."""
    tool, args, names = event["tool"], event["args"], [seat.name for seat in after.seats]

    def of(item) -> dict:
        # `named` is whether the item has a card or a permanent to be called by: a trigger put on the stack with no source is told by its text.
        return {"kind": item.kind, "source": item.source_name, "controller": names[item.controller], "text": item.text, "key": f"item {item.id}",
                "named": item.source is not None or item.obj is not None,
                **({"x": item.x} if item.x is not None else {}), **({"asked_for_by_the_auditor": True} if item.id in asked_for else {})}
    here = {"key": f"event {event['n']}"}
    actor = names[event["seat"]] if event["seat"] is not None else None
    if tool == "combat_damage":
        return {"kind": "combat", **here}
    if tool == "patch":
        return {"kind": "judge", "text": str(args.get("because", "")), **here}
    if was["correcting"]:
        return {"kind": "correction", "controller": actor, "text": str(args.get("because", "")), **here}
    if was["resolving"] is not None:
        return of(was["resolving"])
    if tool == "act":
        return {"kind": "act", "controller": actor, "text": str(args.get("because", "")), **here}
    if tool in ("cast", "activate") and was["paid_for"]:   # nothing was resolving: what changed as the call was made is what the call cost its player
        return {"kind": "payment", "controller": actor, "source": was["paid_for"], "how": "casting" if tool == "cast" else "activating", **here}
    still = {item.id for item in after.stack}
    scripted = [item for item_id, item in was["stack"].items() if item_id not in still and item.script]
    if len(scripted) == 1:   # the table resolved it by its script as this call was made
        return of(scripted[0])
    return {"kind": "unnamed", "by": actor, "tool": tool, "text": " ".join(event["public"]), **here,
            **({"scripted": [of(item) for item in scripted]} if scripted else {})}


def usage(directory: Believed) -> dict:
    """The model calls of every run of a game and what they cost, as the driver wrote them down: {"runs", "model_calls",
    "model_seconds", "estimated_cost_usd" (None if any call was not priced), "unpriced_calls", "reported_cost_usd"}, or
    nothing for a directory that records none."""
    report = directory.read("report.json") if (directory.path / "report.json").is_file() else {}
    runs = [*report.get("earlier_usage", []), *([report["usage"]] if report.get("usage") else [])]
    if not runs and (directory.path / "usage.json").is_file():
        runs = [directory.read("usage.json")]
    if not runs:
        return {}
    costs = [run.get("estimated_cost_usd") for run in runs]
    return {"runs": len(runs), "model_calls": sum(run.get("calls", 0) for run in runs), "model_seconds": round(sum(run.get("seconds", 0) for run in runs)),
            "estimated_cost_usd": None if None in costs else round(sum(costs), 2), "unpriced_calls": sum(run.get("unpriced_calls", 0) for run in runs),
            "reported_cost_usd": round(sum(run.get("reported_cost_usd") or 0 for run in runs), 2)}


def _recorded(directory: Believed, table_turn: int) -> dict:
    """What the driver wrote down of the run, where it did: the clock, the model calls and their cost over every
    run of the game (`usage`), why it stopped, and what it said of the ending. A report older than the journal (a game
    taken up again and still being played) says which table turn it was written at. Of a game that is void from an
    event, the clock and the cost are still the run's; why it stopped and how it ended are of a part that is not
    believed, and are left out."""
    report = directory.read("report.json") if (directory.path / "report.json").is_file() else {}
    recorded = usage(directory)
    recorded |= {key: report[key] for key in ("wall_seconds", *(("stopped", "ending") if directory.cut is None else ())) if report.get(key)}
    if report and report.get("turns_played") != table_turn and directory.cut is None:
        recorded["as_of_table_turn"] = report.get("turns_played")
    return recorded


def _journal_goes_on(directory: Believed) -> dict | None:
    """Of a game that is void from an event: how far its journal goes on, and who it says won, where a saved state says."""
    if directory.cut is None:
        return None
    state = directory.read("state.json") if (directory.path / "state.json").is_file() else {}
    names = [seat["name"] for seat in directory.read("config.json")["table"]["seats"]]
    return {"events": len(directory.whole()) - directory.cut, "winner": names[state["winner"]] if state.get("winner") is not None else None}


def recap(game_dir: str | Path) -> dict:
    """The facts of one game (see the module): JSON-compatible, and what `render` prints."""
    directory = Believed.open(game_dir)
    config = directory.read("config.json")
    names = config.get("seats") or [seat["name"] for seat in config["table"]["seats"]]
    hurts: list[dict] = []          # each time a player lost life, took poison or commander damage, or drew from an empty library
    gone: dict[str, dict] = {}      # permanents that left the battlefield, by what they left to
    casts: dict[tuple, list] = {}   # (table turn, seat) -> the spells it cast
    taken: dict[tuple, int] = {}    # (table turn, seat) -> cards that went from its library to its hand
    turns: dict[int, dict] = {}     # table turn -> its round and whose it was
    commanders = {(index, name): [] for index, seat in enumerate(config["table"]["seats"]) for name in seat.get("commanders", [])}
    eliminations: list[dict] = []
    queued: set[int] = set()        # waiting triggers the auditor queued,
    asked_for: set[int] = set()     # and the stack items their players made of them
    table = None
    for moment in Table.moments(config["table"], directory.events(), card_lookup=directory.card_lookup()):
        event, was = moment.event, _before(moment.table, moment.event)
        table = moment.after()
        game = table.game
        if event["tool"] == "queue_trigger":
            queued |= {t["id"] for t in game.pending_triggers} - was["waiting"]
        elif event["tool"] == "add_trigger" and event["args"].get("pending") in queued:
            asked_for |= {item.id for item in game.stack} - set(was["stack"])
        if was["setup"]:
            continue   # opening hands and mulligans are before the story
        at, actor = was["at"], event["seat"]
        turns.setdefault(at["turn"], {key: at[key] for key in ("turn", "round", "on_the_turn_of")})
        leaving = [s.index for s in game.seats if s.status != "alive" and was["seats"][s.index]["alive"]]
        emptied = [s.index for s in game.seats if s.drew_from_empty and not was["seats"][s.index]["empty_library"] and was["seats"][s.index]["alive"]]
        if "facts" in event:   # the journal says what happened and what each thing was the doing of
            hurt, left, reasons = _read(event, was, game, names, asked_for)
            cause = _named(event["facts"][-1]["cause"] if event["facts"] else None, event, names, asked_for)   # for what no fact tells: a draw from an empty library
        else:                  # a journal from before it did: one cause for the event, worked out, and what changed read from the table before and after
            cause, reasons, hurt = _cause(event, was, game, asked_for), was["losses"], []
            for seat, then in zip(game.seats, was["seats"], strict=True):
                more = {"life": then["life"] - seat.life, "poison": seat.counters.get("poison", 0) - then["poison"],
                        "commander_damage": sum(seat.commander_damage.values()) - then["commander_damage"]}
                more = {what: amount for what, amount in more.items() if amount > 0}
                if then["alive"] and more:
                    hurt.append({"seat": seat.index, **more, "cause": cause | ({"hits": [hit for hit in was["hits"] if hit["seat"] == seat.index]} if cause["kind"] == "combat" else {})})
            still = {game.objects[i].uid for i in game.battlefield}
            left = [(cause, {"name": card["name"], "controller": card["controller"]}) for uid, card in was["field"].items()
                    if uid not in still and card["owner"] not in leaving]   # a leaving player's things go with them
        for seat in emptied:
            found = next((h for h in hurt if h["seat"] == seat), None) or {"seat": seat, "cause": cause}
            hurt += [] if found in hurt else [found]
            found["drew_from_an_empty_library"] = True
        hurts += [{**at, **h, "seat": names[h["seat"]], "life_before": was["seats"][h["seat"]]["life"]} for h in hurt]
        for seat in leaving:
            name = names[seat]
            eliminations.append({**at, "name": name, "life": game.seats[seat].life, "conceded": game.seats[seat].status == "conceded",
                                 "reason": reasons.get(seat), "said": [line for line in event["public"] if name in line],
                                 "last": next((hurt for hurt in reversed(hurts) if hurt["seat"] == name), None)})
        for why, card in left:
            gone.setdefault(why["key"], {**at, "cause": why, "left": []})["left"].append(card)
        if was["cast"] is not None and actor is not None:
            casts.setdefault((at["turn"], actor), []).append(was["cast"]["name"])
            if was["cast"]["commander"] and (was["cast"]["owner"], was["cast"]["name"]) in commanders:
                commanders[was["cast"]["owner"], was["cast"]["name"]].append({"round": at["round"], "turn": at["turn"], "from": was["cast"]["from"]})
        for seat in game.seats:
            drew = sum(1 for i in seat.hand if was["zones"].get(game.objects[i].uid) == "library")
            if drew:
                taken[at["turn"], seat.index] = taken.get((at["turn"], seat.index), 0) + drew
    table = table or directory.replay()   # a journal with nothing after its setup
    game = table.game
    # A living player the table says has lost as the journal ends: only the removal was still to come (`Leavers.close`).
    owed = dict(table.pending_losses())
    ends = {"n": len(directory.events()), "turn": game.turn.number, "round": round_of(game), "on_the_turn_of": names[game.turn.active]}
    eliminations += [{**ends, "name": names[seat], "life": game.seats[seat].life, "conceded": False, "reason": reason, "said": [], "not_yet_removed": True,
                      "last": next((hurt for hurt in reversed(hurts) if hurt["seat"] == names[seat]), None)} for seat, reason in owed.items()]

    lost: dict[tuple, dict] = {}
    for hurt in hurts:
        if hurt.get("life"):
            row = lost.setdefault((hurt["turn"], hurt["seat"]), {**turns[hurt["turn"]], "seat": hurt["seat"], "life": 0, "to": {}})
            row["life"] += hurt["life"]
            # One line for one source: a permanent that triggered sixteen times in a turn, or a turn's two damage steps, is told once,
            # by the first of them, with how many times it was.
            cause = hurt["cause"]
            same = (cause["kind"], cause.get("source"), cause.get("controller"), cause.get("asked_for_by_the_auditor"), None if cause.get("named", True) else cause.get("text"))
            part = row["to"].setdefault(same, {"life": 0, "times": 0, "cause": {**cause, "hits": []} if cause["kind"] == "combat" else cause})
            part["life"], part["times"] = part["life"] + hurt["life"], part["times"] + 1
            part["cause"].get("hits", []).extend(cause.get("hits", []) if cause["kind"] == "combat" else [])
    life_lost = sorted(lost.values(), key=lambda row: (-row["life"], row["turn"]))[:SWINGS]
    for row in life_lost:
        row["to"] = sorted(row["to"].values(), key=lambda part: -part["life"])
    audits = [a for a in directory.lines("audits.jsonl") if "kind" not in a and directory.before_the_cut(a)]
    found = findings(directory)
    return {
        "directory": str(directory.path), "void": directory.void, "journal_goes_on": _journal_goes_on(directory), "seats": names, "over": game.control.kind == "over",
        "winner": names[game.winner] if game.winner is not None else None,
        "at": {"round": round_of(game), "turn": game.turn.number, "on_the_turn_of": names[game.turn.active], "step": game.turn.step},
        "table_turns": len(turns),   # those something happened in: a game stopped at its cap has begun one more
        "standings": [{"name": s.name, "status": "lost" if s.index in owed else s.status, "life": s.life, "hand": len(s.hand),
                       "permanents": sum(1 for i in game.battlefield if game.objects[i].controller == s.index)} for s in game.seats],
        "eliminations": eliminations,
        "swings": {
            "life_lost": life_lost,
            # Of two that took as many, the one that took them from more players comes first.
            # What a player gave up of its own to pay for its own spell or ability (four Treasures for a spell) is a cost, and no swing.
            "permanents_gone": sorted((row for row in gone.values() if len(row["left"]) > 1 and not (
                row["cause"]["kind"] == "payment" and all(card["controller"] == row["cause"]["controller"] for card in row["left"]))),
                                      key=lambda row: (-len(row["left"]), -len({card["controller"] for card in row["left"]}), row["n"]))[:SWINGS],
            "spells_cast": [{**turns[turn], "seat": names[seat], "spells": cast}
                            for (turn, seat), cast in sorted(casts.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:SWINGS] if len(cast) > 1],
            "cards_taken_from_library": [{**turns[turn], "seat": names[seat], "cards": count}
                                         for (turn, seat), count in sorted(taken.items(), key=lambda kv: (-kv[1], kv[0]))[:SWINGS] if count > 1]},
        "commanders": [{"seat": names[seat], "commander": name, "casts": cast} for (seat, name), cast in commanders.items()],
        "audits": {"audits": len(audits), "findings_held_against_play": len(held_against_play(found)), "findings_that_did_not_stand": len(undone(found))},
        "recorded": _recorded(directory, game.turn.number),
    }


def _clip(text: str, limit: int = _CLIP) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def told_cause(cause: dict, victim: str | None = None, *, quoting: int = _CLIP) -> str:
    """A cause in words: what it was and whose. `victim` is the player it happened to, whose own doing reads as its own;
    `quoting` is how much of an ability's text or a player's reason is quoted."""
    def whose(name: str | None) -> str:
        return "its own" if name == victim else f"{name}'s"
    kind, said = cause["kind"], f": \"{_clip(cause.get('text', ''), quoting)}\""
    if kind == "combat":
        hits: dict[tuple, int] = {}
        for hit in cause.get("hits", []):
            key = (hit["source"], hit["controller"], hit["commander"])
            hits[key] = hits.get(key, 0) + hit["amount"]
        return "combat damage" + (" from " + _some([f"{source} {amount} ({whose(controller)}{' commander' * commander})"
                                                    for (source, controller, commander), amount in hits.items()]) if hits else "")
    if cause.get("asked_for_by_the_auditor"):
        return f"a trigger the auditor had {cause['controller']} put on the stack{said}"
    if kind == "spell":
        return f"{cause['source']} ({whose(cause['controller'])} spell" + (f", X={cause['x']}" if "x" in cause else "") + ")"
    if kind in ("activated", "triggered"):
        return f"{cause['source']} ({whose(cause['controller'])} {'trigger' if kind == 'triggered' else 'activated ability'}" + (said if cause.get("text") else "") + ")"
    if kind == "payment":
        return f"the cost of {cause['how']} {cause['source']} ({whose(cause['controller'])})"
    if kind == "rule":
        return f"{RULES.get(cause['rule'], 'a rule the table applies')} (rule {cause['rule']})"
    if kind == "turn":
        return f"the turn's own {cause['step']}"
    if kind == "judge":
        return f"a correction by the judge or the driver{said}"
    if kind == "correction":
        return ("a correction it made itself" if cause["controller"] == victim else f"a correction {cause['controller']} made") + f" after an audit{said}"
    if kind == "act":
        return f"{whose(cause['controller'])} act{said}"
    return f"nothing the journal names (the log of {cause['by'] or 'the table'}'s `{cause['tool']}`{said})"


def _hurt(hurt: dict) -> str:
    counted = [f"{hurt[what]} {words}" for what, words in _HURTS.items() if hurt.get(what)]
    return " and ".join(counted + (["a draw from an empty library"] if hurt.get("drew_from_an_empty_library") else []))


def _some(told: list[str], joined: str = "; ") -> str:
    """The first few of a list, and how many more there were. What is listed is parted by a semicolon: a card's name may
    have a comma of its own ("Helga, Skittish Seer"), and three names read as four."""
    return joined.join(told[:_LISTED]) + (f"{joined}and {len(told) - _LISTED} more" if len(told) > _LISTED else "")


def _counted(names: list[str]) -> str:
    """Names in the order they first came, one that comes several times said once with its number: "Treasure x4"."""
    return _some([name + (f" x{names.count(name)}" if names.count(name) > 1 else "") for name in dict.fromkeys(names)])


def _when(row: dict, whose: str | None = None) -> str:
    return f"round {row['round']}, table turn {row['turn']}, " + ("its own turn" if row["on_the_turn_of"] == whose else f"{row['on_the_turn_of']}'s turn")


def _clock(recorded: dict) -> str:
    parts = [f"{recorded['wall_seconds'] / 60:.0f} min on the clock"] if recorded.get("wall_seconds") else []
    if recorded.get("runs"):
        parts.append(f"{recorded['model_calls']} model calls, {recorded['model_seconds']:,} s of model time, {cost_summary(recorded)}"
                     + (f", over {recorded['runs']} runs" if recorded["runs"] > 1 else ""))
    if not parts:
        return "the directory records no clock and no cost"
    return "; ".join(parts) + (f" (as recorded when it last stopped, at table turn {recorded['as_of_table_turn']})" if "as_of_table_turn" in recorded else "")


_UNDER = " " * 11   # where the lines under a swing begin: under its first word


def _fold(line: str) -> list[str]:
    """A line no wider than `_WIDE` where it can be helped: one that is longer is broken after a semicolon, and what
    is left goes on under it, a little further in."""
    if len(line) <= _WIDE or "; " not in line:
        return [line]
    under = " " * (len(line) - len(line.lstrip()) + 4)
    folded, rest = [], line
    while len(rest) > _WIDE and (cut := rest.rfind("; ", 0, _WIDE)) > len(under):
        folded.append(rest[:cut + 1])
        rest = under + rest[cut + 2:]
    return [*folded, rest]


def _left(out: dict) -> list[str]:
    """One elimination: who, when and why, and on a line under it what last hurt them."""
    # The table's reason where it gave one. Else what is plain from the state, a life total at or under zero; else the log's last words of the player.
    why = "conceded" if out["conceded"] else out["reason"] or (f"left at {out['life']} life" if out["life"] <= 0 else
                                                                "the log says \"" + _clip(out["said"][-1], 2 * _CLIP) + "\"" if out["said"] else "the journal gives no reason")
    why += " (the table had still to remove the player where this reading of the journal ends)" if out.get("not_yet_removed") else ""
    last = out["last"]
    return [f"  {out['name']}, {_when(out, out['name'])}: {why}.",
            *([f"      The last of it: {_hurt(last)} to {told_cause(last['cause'], out['name'])}, from {last['life_before']} life"
               + (f" (in table turn {last['turn']})" if last["turn"] != out["turn"] else "") + "."] if last is not None and not out["conceded"] else [])]


def _life_lost(row: dict) -> list[str]:
    """One player's loss of life in one table turn: on one line where it was to one thing, and else a thing to a line."""
    parts = [f"{part['life']} to {told_cause(part['cause'], row['seat'], quoting=_BRIEF)}" + (f", {part['times']} times" if part["times"] > 1 else "") for part in row["to"]]
    head = f"    {row['life']:>3}  {row['seat']}, {_when(row, row['seat'])}"
    if len(parts) == 1:
        return [f"{head}: {parts[0]}"]
    return [head, *(f"{_UNDER}{part}" for part in parts[:_LISTED]), *([f"{_UNDER}and {len(parts) - _LISTED} more"] if len(parts) > _LISTED else [])]


def _gone(row: dict) -> list[str]:
    """Permanents that left the battlefield at once: when and to what, and under it a line for each player whose they were."""
    whose: dict[str, list] = {}
    for card in row["left"]:
        whose.setdefault(card["controller"], []).append(card["name"])
    return [f"    {len(row['left']):>3}  {_when(row)}: {told_cause(row['cause'], quoting=_BRIEF)}", *(f"{_UNDER}{name}'s: {_counted(cards)}" for name, cards in whose.items())]


def render(recap: dict) -> str:
    """One screen of plain text."""
    at, recorded, swings, audits = recap["at"], recap["recorded"], recap["swings"], recap["audits"]
    current = "as_of_table_turn" not in recorded   # what the driver said of the stop and the ending is of the game as it stands
    lines = [Path(recap["directory"]).name, *said(recap.get("void"))]
    on = recap.get("journal_goes_on")
    if recap["winner"]:
        won = next(s for s in recap["standings"] if s["name"] == recap["winner"])
        lines.append(f"{recap['winner']} won in {_when(at, recap['winner'])}: {won['life']} life, {won['hand']} card(s) in hand, {won['permanents']} permanent(s).")
    elif recap["over"]:
        lines.append(f"The game ended in {_when(at)} with no winner.")
    else:
        alive = [s for s in recap["standings"] if s["status"] == "alive"]
        lines.append(("As far as it is believed, not finished" if on else "Not finished") + f": it stands in {_when(at)}, {at['step']}, with {len(alive)} of "
                     f"{len(recap['seats'])} players alive.")
        lines += [f"  {s['name']:<24}{s['life']:>4} life  {s['hand']:>2} in hand  {s['permanents']:>2} permanent(s)" for s in alive]
        lines += [f"  Why it stopped, as the driver recorded it: {_clip(recorded['stopped'])}"] if recorded.get("stopped") and current else []
    if on:
        lines.append(f"  The journal goes on for {on['events']} more event(s)" + (f", to a win by {on['winner']}" if on["winner"] else "") + ": none of that is believed.")
    lines += [f"{recap['table_turns']} table turns; {audits['audits']} audit(s), {audits['findings_held_against_play']} finding(s) held against play (notes aside)"
              + (f", and {audits['findings_that_did_not_stand']} more that did not stand" if audits.get("findings_that_did_not_stand") else "") + ".",
              _clock(recorded)[:1].upper() + _clock(recorded)[1:] + (" (the whole run, the part that is void included)" if on and recorded else "") + "."]
    if recorded.get("ending") and current:
        lines.append(f"The driver recorded of the ending: {recorded['ending']}.")
    lines += ["", "ELIMINATIONS, in order" + ("" if recap["eliminations"] else ": none"), *(line for out in recap["eliminations"] for line in _left(out))]
    lines += ["", f"BIGGEST SWINGS  the {SWINGS} largest of each kind, where there were that many. Beside each is what the journal names for it:",
              "                the spell or ability that was resolving, the attackers that dealt it, what a player was paying for,",
              "                or who acted and the reason they gave.",
              "  life one player lost in one table turn:"]
    lines += [line for row in swings["life_lost"] for line in _life_lost(row)] or ["    none"]
    lines.append("  permanents that left the battlefield at once (two or more, leaving out what a player owned when they lost and what one gave up to pay for its own spell):")
    lines += [line for row in swings["permanents_gone"] for line in _gone(row)] or ["    none"]
    lines.append("  spells one player cast in one table turn (two or more):")
    lines += [f"    {len(row['spells']):>3}  {row['seat']}, {_when(row, row['seat'])}: {_counted(row['spells'])}" for row in swings["spells_cast"]] or ["    none"]
    lines.append("  cards one player took from its library into its hand in one table turn (two or more; a card searched for counts as a card drawn does):")
    lines += [f"    {row['cards']:>3}  {row['seat']}, {_when(row, row['seat'])}" for row in swings["cards_taken_from_library"]] or ["    none"]
    lines += ["", "COMMANDERS"]
    lines += [f"  {row['commander']} ({row['seat']}): " + (f"cast {len(row['casts'])} time(s), in round(s) " + ", ".join(
        f"{cast['round']}" + (f" (from its owner's {cast['from']})" if cast["from"] != "command" else "") for cast in row["casts"]) if row["casts"] else "never cast")
        for row in recap["commanders"]] or ["  none"]
    return "\n".join(folded for line in lines for folded in _fold(line))
