"""An audited solo goldfish: one agent pilots a deck against one to three seats that never act.

It answers the cheap questions (how fast and how reliably does the deck do its thing). It is a pod whose seats after the
first are passive: the same driver, briefings, hook library, audits and corrections as a multiplayer game, with seats
the driver always passes for. One goldfish measures a deck that wins by damage; three measure one that must beat a
table, as a deck that wins by drawing each opponent out or acts in each opponent's upkeep does. What is its own is the
question it asks of the pilot and the report it writes.
"""

from __future__ import annotations

import re
import secrets
from pathlib import Path

from ..agents import Nobody, Roles, Runner, cost_summary
from ..audit import SERIOUS
from ..cards import CardDatabase, read_decklist, resolve, validate_deck
from ..rules import RulesReference
from ..table import Table
from .gamedir import GameDirectory, table_lookup
from .pod import Pod

PILOT, GOLDFISH = 0, 1

TOLD = """\
This game is a solo test of your deck. {others} never {does} anything: {each} 40 life and a library of 99 basic lands, \
plays no cards, never responds and never blocks, and the table passes for {them}. Pilot the deck as a strong player \
would, to show what it can do: make your land drops, develop your mana, cast your spells and your commander when it is \
sensible, and attack when you have attackers. {win} Sequence carefully and do not waste mana."""
CONTEXT = ("A solo test of Pilot's deck that stands in for a four-player Commander game, so multiplayer rules apply: the "
           "player who goes first draws on their first turn. {others} {is_} stand-in {opponents} that never {acts}; the driver "
           "passes and declares no blocks for {them}.")


def _names(opponents: int) -> list[str]:
    return ["Goldfish"] if opponents == 1 else [f"Goldfish {n}" for n in range(1, opponents + 1)]


def _told(opponents: int) -> tuple[str, str]:
    """The pilot's briefing and the auditor's context, for one goldfish or several."""
    fish = _names(opponents)
    one = opponents == 1
    others = f"The other seat, {fish[0]}," if one else f"The other seats, {', '.join(fish[:-1])} and {fish[-1]},"
    told = TOLD.format(others=others, does="does" if one else "do", each="it has" if one else "each has", them="it" if one else "them",
                       win="" if one else "You win when all of them have lost, as in a real game.")
    context = CONTEXT.format(others=" and ".join(fish) if not one else fish[0], is_="is a" if one else "are",
                             opponents="opponent" if one else "opponents", acts="acts" if one else "act", them="it" if one else "them")
    return told.replace("  ", " "), context


def goldfish(deck_path: str | Path, runner: Runner, auditor_runner: Runner, database: CardDatabase, *, turns: int = 5,
             seed: int | None = None, out_root: str | Path = "games", rules: RulesReference | None = None,
             hook_library: str | Path | None = None, background_audits: bool = True, opponents: int = 1, primer: bool = False,
             echo=lambda line: print(line, flush=True)) -> dict:
    """Play `turns` pilot turns against `opponents` goldfish (one to three). `runner` plays the pilot and
    `auditor_runner` audits; give both the same Budget to cap the whole run. `deck_path` is a list or a deck project;
    with `primer` the pilot is given the project's primer, as `pod --primers` gives it. Returns the report; everything
    is also written to a directory."""
    from ..workshop.project import deck_argument  # the workshop reads games, so it is imported here and not at the top
    if not 1 <= opponents <= 3:
        raise ValueError("A goldfish has one to three opponents.")
    list_path, project = deck_argument(deck_path)
    told_primer = project.primer() if project and primer else ""
    if primer and not told_primer:
        raise ValueError(f"No primer to give: {deck_path} is not a deck project with a primer.md.")
    decklist = read_decklist(list_path)
    deck = resolve(decklist, database, online=True)
    issues = validate_deck(deck, database)
    if deck.unknown or not deck.commanders:
        raise ValueError("The deck has unrecognized cards or no commander; run `fcsim deck check` first.")
    seed = seed if seed is not None else secrets.randbelow(2 ** 31)
    directory = GameDirectory(out_root, f"goldfish_{deck.commanders[0].name}", seed)
    names = ["Pilot", *_names(opponents)]
    seats = [{"name": "Pilot", "commanders": [c.name for c in deck.commanders], "library": [c.name for c in deck.library()]},
             *({"name": name, "commanders": [], "library": ["Wastes"] * 99} for name in names[1:])]
    table = Table(seats, seed=seed, first=PILOT, gated="turn", on_event=directory.journal, card_lookup=table_lookup(database))
    roles = Roles(seats=[runner, *(Nobody() for _ in names[1:])], auditor=auditor_runner)
    directory.write("decks/seat-0.txt", decklist.to_mtgo())
    if told_primer:
        directory.write("decks/seat-0.primer.md", told_primer)  # exactly what the pilot was told, frozen with the game
    directory.pin_cards({c.name for c in deck.commanders} | {c.name for c, _ in deck.cards}, database)
    directory.pin_rules(rules)
    directory.write("config.json", {"mode": "goldfish", "deck": str(deck_path), "turns": turns, "opponents": opponents, "primer": bool(told_primer), "seats": names, "table": table.config,
                                    "pilot_model": runner.model, "auditor_model": auditor_runner.model,
                                    "pilot_backend": getattr(runner, "backend", "custom"),
                                    "auditor_backend": getattr(auditor_runner, "backend", "custom"), "roles": roles.record(),
                                    "deck_issues": [i.to_dict() for i in issues]})
    for issue in issues:  # a playtest may use a list that is not tournament-legal, such as 104 cards mid-cut
        echo(f"note: {issue.message} Playing it as it is.")
    told, context = _told(opponents)
    pod = Pod(directory, table, names, [deck, *(None for _ in names[1:])], roles, database, turns, rules, echo,
              passive=frozenset(range(1, len(names))), context=context, told=told, primers=[told_primer, *("" for _ in names[1:])],
               hook_library=hook_library, background_audits=background_audits)
    played = pod.play()
    report = {"directory": str(directory.path), "seed": seed, "turns": _turns(played, len(names)), "stopped": played["stopped"],
              "deck_issues": [issue.message for issue in issues], "metrics": metrics(table), "usage": played["usage"],
              "wall_seconds": played["wall_seconds"], "journal": played["journal"]}
    directory.write("report.json", report)
    directory.write("report.md", render(report, deck))
    return report


def _round(table_turn: int, seats: int) -> int:
    """The round a table turn falls in, the pilot's own count of its turns: the pilot takes table turns 1, 1 + seats, ..."""
    return (table_turn - 1) // seats + 1


def _turns(played: dict, seats: int) -> list[dict]:
    """The pilot's wakes as the goldfish report tells them: each with the pilot's own count of its turns, and the audit of
    its table turn on the last wake of that turn."""
    entries = [{"turn": 0 if wake["kind"] == "mulligan" else _round(wake["turn"], seats), "table_turn": wake["turn"], "kind": wake["kind"],
                "summary": wake["summary"], "tool_calls": wake["tool_calls"], "tool_errors": wake["tool_errors"], "forced_to_end": bool(wake["forced"]),
                "seconds": wake["seconds"], "estimated_cost_usd": wake["estimated_cost_usd"], "events": wake["events"]}
               for wake in played["wakes"] if wake["seat"] == PILOT]
    for audit in played["audits"]:
        last = next((entry for entry in reversed(entries) if entry["table_turn"] == audit["turn"] and entry["kind"] != "mulligan"), None)
        if last is not None and "audit" not in last:
            last["audit"] = {key: audit[key] for key in ("verdict", "findings", "hooks", "seconds") if key in audit}
            if audit.get("hooks"):
                last["hooks_applied"] = "hooks_error" not in audit
    return entries


def metrics(table: Table) -> dict:
    """What the log says about the pilot's development, turn by turn."""
    by_turn: dict[int, dict] = {}
    seats = len(table.game.seats)
    for event in table.events:
        if event["seat"] != PILOT or event["turn"] < 1 or (event["turn"] - 1) % seats:
            continue
        row = by_turn.setdefault(_round(event["turn"], seats), {"lands": 0, "spells": [], "attacked": False, "warnings": 0})
        row["warnings"] += len(event["lints"])
        if event["tool"] == "play_land":
            row["lands"] += 1
        elif event["tool"] == "cast":
            row["spells"].append(re.sub(r"^.*? casts (.*?) from .*$", r"\1", event["public"][0]))
        elif event["tool"] == "declare_attackers" and event["args"].get("attacks"):
            row["attacked"] = True
    game = table.game
    pilot = game.seats[PILOT]
    return {"turns": by_turn, "goldfish_life": [seat.life for seat in game.seats[GOLDFISH:]],
            "goldfish_library": [len(seat.library) for seat in game.seats[GOLDFISH:]], "pilot_life": pilot.life, "cards_in_hand": len(pilot.hand),
            "permanents": sum(1 for i in game.battlefield if game.objects[i].controller == PILOT),
            "commander_casts": pilot.commander_casts, "mulligans": pilot.mulligans}


def _fish(metrics: dict) -> str:
    """Where the goldfish stand: one, or several by number."""
    stands = list(zip(metrics["goldfish_life"], metrics["goldfish_library"]))
    if len(stands) == 1:
        return f"Goldfish at {stands[0][0]} life, {stands[0][1]} cards in library"
    return "; ".join(f"Goldfish {n} at {life} life, {cards} in library" for n, (life, cards) in enumerate(stands, 1))


def render(report: dict, deck) -> str:
    m = report["metrics"]
    lines = [f"# Goldfish: {' + '.join(c.name for c in deck.commanders)}", "",
             f"Seed {report['seed']}. Mulligans: {m['mulligans']}. After the last turn: "
             f"{_fish(m)}. Pilot: {m['permanents']} permanents, {m['cards_in_hand']} cards in hand. "
             f"Commander casts: {m['commander_casts'] or 'none'}.",
             *[f"\nPlayed as listed although: {message}" for message in report.get("deck_issues", [])],
             "", "| Turn | Lands | Spells cast | Attacked | Audit | Pilot's summary |", "| --- | --- | --- | --- | --- | --- |"]
    for number in sorted({entry["turn"] for entry in report["turns"] if entry["kind"] != "mulligan"}):
        wakes = [entry for entry in report["turns"] if entry["turn"] == number and entry["kind"] != "mulligan"]
        row = m["turns"].get(number, {"lands": 0, "spells": [], "attacked": False})
        audits = [entry["audit"] for entry in wakes if entry.get("audit")]
        serious = [f for audit in audits for f in audit.get("findings", []) if f["kind"] in SERIOUS]
        mark = "not audited" if not audits else "ok" if not serious else "; ".join(f"{f['kind']}: {f['summary']}" for f in serious)
        summary = " / ".join(" ".join(entry["summary"].split()) for entry in wakes if entry["summary"].strip()).replace("|", "/")
        lines.append(f"| {number} | {row['lands']} | {', '.join(row['spells']) or '-'} | {'yes' if row['attacked'] else '-'} "
                     f"| {mark.replace('|', '/')} | {summary}{' (turn ended by the driver)' if any(entry['forced_to_end'] for entry in wakes) else ''} |")
    findings = sum(len([f for f in (e.get("audit") or {}).get("findings", []) if f["kind"] in SERIOUS]) for e in report["turns"])
    errors = sum(len(e["tool_errors"]) for e in report["turns"])
    usage = report["usage"]
    lines += ["", "## Rules health", "",
              f"{findings} auditor finding(s) across {sum(1 for e in report['turns'] if e.get('audit'))} audits; "
              f"{errors} rejected tool call(s). A turn in which the table verified everything that was done is not sent to the "
              "auditor; a finding is put to the pilot to correct, as in any game.",
              "", "## Usage", "",
              f"{usage['calls']} model calls, {usage['seconds']:.0f} seconds of model time, "
              f"{cost_summary(usage)}."]
    if report["stopped"]:
        lines += ["", f"**Stopped early:** {report['stopped']}"]
    return "\n".join(lines) + "\n"
