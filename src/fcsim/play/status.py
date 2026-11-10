"""Read a game directory: where the game stands, and where its time went.

Works on a game that is still being played, since the journal, transcripts and audits are
appended as it goes.

A wake's record in a transcript has changed once, and both forms are read. Since a `plan` is one call that makes
several, a wake says the round trips its model made (`tool_calls`) and the calls made at the table (`calls_made`), and
its `calls` hold the plan as one record followed by its steps, each marked `within`. Before that every call was a
round trip, and a record has `tool_calls` alone.

Which calls could have been spared is the question of every round of work on speed, so the order of a wake's calls is
counted too (`call_sequences`): the plans and how far each got, the wakes that were one round trip, the pairs of round
trips that most often followed one another, and how far each pass a player made moved the game before that player
had to call again.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from ..table import STEPS
from .gamedir import GameDirectory

LAND_DROP_ROUNDS = 6  # a seat's own first turns, in which a turn without a land drop is counted (pilot record, rubric, report)


def round_of(game) -> int:
    """The round a game is in: the active player's own turn number. It is what the table stamps on every event and tells
    every player ("Round 9, The Wise Mothman's turn"), and the one meaning "round" has in everything computed from a
    journal: a turn's round, the round a card was drawn or played in, the round a seat left in. A seat's own turns taken
    is a different number once the players have taken unequal turns, and before this the rubric and the pilot record each
    used one: Zuko "left in round 9" and "left the game in round 8" of the same game."""
    return game.seats[game.turn.active].turns_taken


class Leavers:
    """Who has left a game, and when, as a replay goes by. `see` is given the table ahead of each event, and once more
    when the journal ends: a seat found gone left during the event before, so it is put down with the turn, round and
    active player of that event. `out` is {seat: {"turn", "round", "active", "conceded"}}."""

    def __init__(self) -> None:
        self.out: dict[int, dict] = {}
        self.last = {"turn": 0, "round": 0, "active": None}

    def see(self, game) -> None:
        for seat in game.seats:
            if seat.status != "alive" and seat.index not in self.out:
                self.out[seat.index] = {**self.last, "conceded": seat.status == "conceded"}
        if game.control.kind != "setup":
            self.last = {"turn": game.turn.number, "round": round_of(game), "active": game.turn.active}


def land_drop_open(game) -> bool:
    """Whether the active player could play a land now, as rule 305.1 has it and the table holds it: it has priority in
    a main phase of its own turn with the stack empty, and has played none this turn. A land drop is missed with a land
    in hand at such a moment, and at no other: a land drawn in the end step was never there to be played."""
    turn, control = game.turn, game.control
    return turn.step in ("main1", "main2") and not game.stack and control.kind == "priority" and control.seats == [turn.active] and not turn.land_plays


def lands_in_hand(game, seat: int, lookup) -> list[str]:
    """The names of the land cards in a seat's hand, by what the table was told of each card (`lookup`)."""
    def land(obj) -> bool:
        return "land" in obj.type_line.lower() or "Land" in ((lookup(obj.name) if lookup else None) or {}).get("types", [])
    return [game.objects[i].name for i in game.seats[seat].hand if land(game.objects[i])]


def held_against_play(audits: list[dict]) -> list[dict]:
    """The findings of these audits that were held against play: every one but a note, each with its audit's turn."""
    return [{"turn": audit["turn"], "kind": finding["kind"], "seat": finding.get("seat"), "summary": finding["summary"]}
            for audit in audits for finding in audit.get("findings", []) if finding["kind"] != "note"]


_LOOKS = frozenset({"get_view", "get_notes", "get_log", "lookup_card", "lookup_rule"})


def made(wake: dict) -> list[dict]:
    """The calls a wake made at the table and of its references: every call but a `plan` itself, which is its steps."""
    return [call for call in wake.get("calls", []) if call["tool"] != "plan"]


def calls_made(wake: dict) -> int:
    """How many calls a wake made, a plan counted as the steps it made: `tool_calls` in a record from before there were plans."""
    return wake.get("calls_made", wake["tool_calls"])


def round_trips(wake: dict) -> list[dict]:
    """The calls a wake's model made itself, in order: a plan is one, and a call made within a plan, or made first to
    reach the call that was asked for, is none (`within`)."""
    return [call for call in wake.get("calls", []) if not call.get("within")]


def _passes(wakes: list[dict], events: list[dict]) -> dict:
    """The passes the players made. `called` is the `pass_priority` calls themselves, a step of a plan among them, and how
    many said `until`. `journalled` is what the journal holds of a wake's seat while that wake was open, which has the
    passes chained to another call as well (a cast passes priority), each by how far the game had moved when the same
    player next called: `one_step_later` is the pass that bought one step and then another call. A pass with `until` is
    a pass through several steps by design. `journalled` is None for records that do not say which events a wake made."""
    called = [call for wake in wakes for call in wake.get("calls", []) if call["tool"] == "pass_priority" and not call.get("error")]
    own: dict[int, list[dict]] = {}
    for wake in sorted((w for w in wakes if w.get("events")), key=lambda w: w["events"][0]):
        seat = wake.get("seat", 0)
        own.setdefault(seat, []).extend(event for event in events[wake["events"][0]:wake["events"][1]] if event.get("seat") == seat)
    found = Counter()
    for made in own.values():
        for event, later in zip(made, [*made[1:], None], strict=True):
            if event["tool"] != "pass_priority":
                continue
            ahead = None if later is None or later["turn"] != event["turn"] else STEPS.index(later["step"]) - STEPS.index(event["step"])
            found["with_until" if (event.get("args") or {}).get("until") else "no_later_call" if later is None else
                  "same_step" if ahead == 0 else "one_step_later" if ahead == 1 else "further_on"] += 1
    kinds = ("with_until", "same_step", "one_step_later", "further_on", "no_later_call")
    return {"called": len(called), "called_with_until": sum(1 for call in called if (call.get("arguments") or {}).get("until")),
            "journalled": {"passes": sum(found.values()), **{kind: found[kind] for kind in kinds}} if own else None}


def call_sequences(wakes: list[dict], events: list[dict], names: list[str]) -> dict:
    """What the order of the players' calls shows (see the module)."""
    trips = [round_trips(wake) for wake in wakes]
    plans = []
    for wake in wakes:
        for call in wake.get("calls", []):
            if call["tool"] == "plan":
                plan = call.get("plan") or {}
                plans.append({"turn": wake.get("table_turn", wake["turn"]), "seat": names[wake.get("seat", 0)], "steps": plan.get("steps", len((call.get("arguments") or {}).get("steps") or [])),
                              "made": plan.get("made", 0), "stopped": plan.get("stopped") or (f"refused whole ({call['error']})" if call.get("error") else None)})
    pairs = Counter((first["tool"], then["tool"]) for made in trips for first, then in zip(made, made[1:], strict=False))
    single = Counter(made[0]["tool"] for made in trips if len(made) == 1)
    return {"round_trips": sum(map(len, trips)), "wakes": len(wakes), "wakes_of_no_round_trip": sum(1 for made in trips if not made),
            "plans": {"count": len(plans), "steps": sum(p["steps"] for p in plans), "made": sum(p["made"] for p in plans),
                      "stopped_early": sum(1 for p in plans if p["stopped"]), "each": plans},
            "wakes_of_one_round_trip": {"count": sum(single.values()), "by_tool": dict(single.most_common())},
            "pairs": {"count": sum(pairs.values()), "commonest": [{"first": first, "then": then, "count": count} for (first, then), count in pairs.most_common(8)]},
            "passes": _passes(wakes, events)}


def status(game_dir: str | Path) -> dict:
    directory = GameDirectory.open(game_dir)
    config, events = directory.read("config.json"), directory.events()
    names = config.get("seats") or [seat["name"] for seat in config["table"]["seats"]]
    state = directory.read("state.json") if (directory.path / "state.json").is_file() else None
    rows = [row for index in range(len(names)) for row in directory.lines(f"transcript-seat-{index}.jsonl")]
    wakes = [r for r in rows if "tool_calls" in r and "seconds" in r]  # the other rows are tool-less questions
    talk = [r for r in rows if r.get("kind") == "reply"]
    triage = [r for r in rows if r.get("kind") == "triage"]
    checks = directory.lines("audits.jsonl")
    audits = [a for a in checks if "kind" not in a]
    rulings = [a for a in checks if a.get("kind") == "ruling"]      # a judge's decisions on contested findings
    refreshes = [a for a in checks if a.get("kind") == "characteristics"]  # power and toughness, before blocks
    last = events[-1]
    by_turn: dict[int, dict] = {}
    for wake in wakes:
        turn = by_turn.setdefault(wake.get("table_turn", wake["turn"]), {"wakes": 0, "seconds": 0.0, "tool_calls": 0, "calls_made": 0})
        turn["wakes"] += 1
        turn["seconds"] += wake["seconds"]
        turn["tool_calls"] += wake["tool_calls"]
        turn["calls_made"] += calls_made(wake)
    for audit in checks:
        by_turn.setdefault(audit["turn"], {"wakes": 0, "seconds": 0.0, "tool_calls": 0, "calls_made": 0})["audit_seconds"] = \
            by_turn[audit["turn"]].get("audit_seconds", 0) + (audit.get("seconds") or 0)
    idle = [w for w in wakes if not any(c["tool"] not in _LOOKS | {"pass_priority", "write_notes"} for c in made(w))]
    calls = call_sequences(wakes, events, names)
    return {
        "directory": str(directory.path), "seats": names, "events": len(events),
        # Where the journal stands, by its last event's own stamp. The round was once the most turns any seat had taken, which is a
        # round later than the table's once a capped game has begun the turn it stopped at; a journal from before events
        # carried their round says what its saved state says of the active player.
        "at": {"round": last.get("round") or (state["seats"][state["turn"]["active"]].get("turns_taken") if state else None) or "?",
               "table_turn": last["turn"], "step": last["step"]},
        "standings_at_table_turn": state["turn"]["number"] if state else None,
        "standings": [{"name": s["name"], "status": s["status"], "life": s["life"], "hand": len(s["hand"]),
                       "permanents": sum(1 for o in state["objects"].values() if o["zone"] == "battlefield" and o["controller"] == s["index"]),
                       "commander_casts": s["commander_casts"]} for s in state["seats"]] if state else [],
        "winner": names[state["winner"]] if state and state.get("winner") is not None else None,
        "time": {
            "wakes": len(wakes), "wake_seconds": round(sum(w["seconds"] for w in wakes)),
            "seconds_per_wake": round(sum(w["seconds"] for w in wakes) / len(wakes), 1) if wakes else None,
            "wakes_that_only_looked_and_passed": len(idle), "their_seconds": round(sum(w["seconds"] for w in idle)),
            "tool_calls": sum(w["tool_calls"] for w in wakes), "calls_made": sum(calls_made(w) for w in wakes),
            "plans": calls["plans"]["count"], "calls_made_in_plans": sum(1 for w in wakes for c in made(w) if c.get("within") == "plan"),
            "plans_stopped_short": calls["plans"]["stopped_early"],
            "calls_by_tool": dict(Counter(c["tool"] for w in wakes for c in made(w)).most_common(10)),
            "rejected_calls": dict(Counter(e["error"] for w in wakes for e in w["tool_errors"])),
            "wakes_the_driver_finished": sum(1 for w in wakes if w.get("forced") or w.get("forced_to_end")),
            "triage_questions": len(triage), "triage_said_respond": sum(1 for t in triage if t["respond"]),
            "triage_seconds": round(sum(t.get("seconds") or 0 for t in triage)),
            "talk_questions": len(talk), "talk_answered": sum(1 for t in talk if t["reply"]), "talk_seconds": round(sum(t["seconds"] for t in talk)),
            "audits": len(audits), "audit_seconds": round(sum(a.get("seconds") or 0 for a in audits)),
            "refreshes": len(refreshes), "refresh_seconds": round(sum(a.get("seconds") or 0 for a in refreshes)),
            "rulings": len(rulings), "ruling_seconds": round(sum(a.get("seconds") or 0 for a in rulings)),
            "slowest_wakes": [{"seat": names[w["seat"]] if "seat" in w else names[0], "turn": w.get("table_turn", w["turn"]),
                               "kind": w["kind"], "seconds": w["seconds"], "tool_calls": w["tool_calls"], "calls_made": calls_made(w)}
                              for w in sorted(wakes, key=lambda w: -w["seconds"])[:5]],
        },
        "by_turn": {turn: {k: round(v, 1) if isinstance(v, float) else v for k, v in row.items()} for turn, row in sorted(by_turn.items())},
        "calls": calls,
        "rulings": [{"turn": r["turn"], "seat": names[r["seat"]], "decision": r["decision"], "explanation": r["explanation"]} for r in rulings],
        "findings": held_against_play(audits),
    }


def _sequences(calls: dict) -> list[str]:
    """The call sequences, a line each."""
    plans, single, pairs, passes = calls["plans"], calls["wakes_of_one_round_trip"], calls["pairs"], calls["passes"]
    sizes = [plan["steps"] for plan in plans["each"]]
    lines = ["", f"CALLS  {calls['round_trips']} round trips in {calls['wakes']} wakes",
             f"  plans: {plans['count']}" + (f", carrying {plans['steps']} steps ({min(sizes)} to {max(sizes)} a plan), {plans['made']} of them made; "
                                           f"{plans['stopped_early']} stopped early" if plans["count"] else "")]
    lines += [f"    turn {plan['turn']}, {plan['seat']}: made {plan['made']} of {plan['steps']}: {plan['stopped']}" for plan in plans["each"] if plan["stopped"]][:5]
    lines.append(f"  wakes of one round trip: {single['count']} of {calls['wakes']}" + (" (" + ", ".join(f"{tool} {n}" for tool, n in single["by_tool"].items()) + ")" if single["count"] else "")
                 + (f"; of none: {calls['wakes_of_no_round_trip']}" if calls["wakes_of_no_round_trip"] else ""))
    lines.append(f"  round trips that followed another in the same wake: {pairs['count']}" + ("; the commonest: " + "; ".join(
        f"{pair['first']} then {pair['then']} {pair['count']}" for pair in pairs["commonest"]) if pairs["count"] else ""))
    lines.append(f"  passes: {passes['called']} `pass_priority` calls, {passes['called_with_until']} of them with `until`")
    if journalled := passes["journalled"]:
        lines.append(f"    in the journal the players' wakes made {journalled['passes']} passes, those chained to another call included, {journalled['with_until']} with `until`; of the other "
                     f"{journalled['passes'] - journalled['with_until']}, the same player's next call came in the same step after {journalled['same_step']}, one step later "
                     f"after {journalled['one_step_later']}, further on after {journalled['further_on']}" + (f", and never after {journalled['no_later_call']}" if journalled["no_later_call"] else ""))
    return lines


def render(report: dict) -> str:
    at, time = report["at"], report["time"]
    lines = [f"{report['directory']}", f"{report['events']} events; round {at['round']} (table turn {at['table_turn']}), {at['step']}"
             + (f"; winner: {report['winner']}" if report["winner"] else ""), ""]
    wide = max((len(s["name"]) for s in report["standings"]), default=0) + 2   # a name longer than its column ran into the word after it
    lines += [f"  {s['name']:<{wide}}{s['status']:<11}{s['life']:>4} life  {s['hand']} in hand  {s['permanents']:>2} permanents"
              + (f"  commander cast x{sum(s['commander_casts'].values())}" if s["commander_casts"] else "") for s in report["standings"]]
    if report["standings"] and report["standings_at_table_turn"] < at["table_turn"]:   # saved at each turn's end: a game being played is ahead of it
        lines.append(f"  (as the table stood when table turn {report['standings_at_table_turn']} began; the journal has gone on since)")
    trips = f"{time['tool_calls']} tool calls" if time["calls_made"] == time["tool_calls"] else \
        (f"{time['tool_calls']} round trips for {time['calls_made']} calls ({time['plans']} plans made {time['calls_made_in_plans']} of them, "
         f"{time['plans_stopped_short']} stopped short)")
    lines += ["", f"TIME  {time['wakes']} wakes, {time['wake_seconds']}s of model time ({time['seconds_per_wake']}s each), "
                  f"{trips}; {time['audits']} audits, {time['audit_seconds']}s; "
                  + (f"{time['refreshes']} power/toughness checks before blocks, {time['refresh_seconds']}s; " if time["refreshes"] else "") +
                  f"{time['triage_questions']} respond-or-pass questions ({time['triage_said_respond']} said respond), {time['triage_seconds']}s"
                  + (f"; {time['talk_questions']} questions at the table ({time['talk_answered']} answered), {time['talk_seconds']}s" if time["talk_questions"] else ""),
              f"  {time['wakes_that_only_looked_and_passed']} wakes only looked and passed ({time['their_seconds']}s); "
              f"{time['wakes_the_driver_finished']} the driver had to finish; rejected calls {time['rejected_calls'] or 'none'}",
              "  calls: " + ", ".join(f"{tool} {n}" for tool, n in time["calls_by_tool"].items()),
              "  slowest: " + "; ".join(f"{w['seat']} turn {w['turn']} {w['kind']} {w['seconds']:.0f}s/{w['calls_made']} calls" for w in time["slowest_wakes"]),
              *_sequences(report["calls"]),
              "", "BY TABLE TURN  wakes, model seconds, round trips, calls made, audit seconds"]
    lines += [f"  {turn:>3}  {row['wakes']:>3} {row['seconds']:>7.0f}s {row['tool_calls']:>4} {row['calls_made']:>4} {row.get('audit_seconds', 0):>6.0f}s"
              for turn, row in report["by_turn"].items()]
    if report["findings"]:
        lines += ["", "AUDITOR FINDINGS"] + [f"  turn {f['turn']} {f['kind']} (seat {f['seat']}): {f['summary'][:150]}" for f in report["findings"]]
    if report["rulings"]:
        lines += ["", "THE JUDGE'S RULINGS"] + [f"  turn {r['turn']} {r['decision']} ({r['seat']} contested): {r['explanation'][:200]}" for r in report["rulings"]]
    return "\n".join(lines)
