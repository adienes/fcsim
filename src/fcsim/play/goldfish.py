"""An audited solo goldfish: one agent pilots a deck against a seat that never acts.

It answers the cheap questions (how fast and how reliably does the deck do its thing). It is a pod of two seats, the
second of them passive: the same driver, briefings, hook library, audits and corrections as a multiplayer game, with a
seat the driver always passes for. What is its own is the question it asks of the pilot and the report it writes.
"""

from __future__ import annotations

import re
import secrets
from pathlib import Path

from ..agents import Roles, Runner, cost_summary
from ..audit import SERIOUS
from ..cards import CardDatabase, read_decklist, resolve, validate_deck
from ..rules import RulesReference
from ..table import Table
from .briefing import deck_reference
from .gamedir import GameDirectory, table_lookup
from .pod import _Pod

PILOT, GOLDFISH = 0, 1

TOLD = """\
This game is a solo test of your deck. The other seat, Goldfish, never does anything: it has 40 life, plays no cards, \
never responds and never blocks, and the table passes for it. Pilot the deck as a strong player would, to show what it \
can do: make your land drops, develop your mana, cast your spells and your commander when it is sensible, and attack \
Goldfish when you have attackers. Sequence carefully and do not waste mana."""
CONTEXT = ("A solo test of Pilot's deck that stands in for a four-player Commander game, so multiplayer rules apply: the "
           "player who goes first draws on their first turn. Goldfish is a stand-in opponent that never acts; the driver "
           "passes and declares no blocks for it.")

_deck_reference = deck_reference  # the name the workshop imports it by


class _Nobody:
    """The runner of a seat nobody plays: it is never asked anything."""
    backend, model, effort = "none", None, None

    def ask(self, *_, **__):
        raise AssertionError("the passive seat was asked something")


def goldfish(deck_path: str | Path, runner: Runner, auditor_runner: Runner, database: CardDatabase, *, turns: int = 5,
             seed: int | None = None, out_root: str | Path = "games", rules: RulesReference | None = None,
             hook_library: str | Path | None = None, background_audits: bool = True, echo=lambda line: print(line, flush=True)) -> dict:
    """Play `turns` pilot turns. `runner` plays the pilot and `auditor_runner` audits; give both the
    same Budget to cap the whole run. Returns the report; everything is also written to a directory."""
    decklist = read_decklist(deck_path)
    deck = resolve(decklist, database, online=True)
    issues = validate_deck(deck, database)
    if deck.unknown or not deck.commanders:
        raise ValueError("The deck has unrecognized cards or no commander; run `fcsim deck check` first.")
    seed = seed if seed is not None else secrets.randbelow(2 ** 31)
    directory = GameDirectory(out_root, f"goldfish_{deck.commanders[0].name}", seed)
    names = ["Pilot", "Goldfish"]
    seats = [{"name": "Pilot", "commanders": [c.name for c in deck.commanders], "library": [c.name for c in deck.library()]},
             {"name": "Goldfish", "commanders": [], "library": ["Wastes"] * 60}]
    table = Table(seats, seed=seed, first=PILOT, gated="turn", on_event=directory.journal, card_lookup=table_lookup(database))
    roles = Roles(seats=[runner, _Nobody()], auditor=auditor_runner)
    directory.write("decks/seat-0.txt", decklist.to_mtgo())
    directory.pin_cards({c.name for c in deck.commanders} | {c.name for c, _ in deck.cards}, database)
    directory.pin_rules(rules)
    directory.write("config.json", {"mode": "goldfish", "deck": str(deck_path), "turns": turns, "seats": names, "table": table.config,
                                    "pilot_model": runner.model, "auditor_model": auditor_runner.model,
                                    "pilot_backend": getattr(runner, "backend", "custom"),
                                    "auditor_backend": getattr(auditor_runner, "backend", "custom"), "roles": roles.record(),
                                    "deck_issues": [i.to_dict() for i in issues]})
    for issue in issues:  # a playtest may use a list that is not tournament-legal, such as 104 cards mid-cut
        echo(f"note: {issue.message} Playing it as it is.")
    pod = _Pod(directory, table, names, [deck, None], roles, database, turns, rules, echo, passive=frozenset({GOLDFISH}), context=CONTEXT, told=TOLD,
               hook_library=hook_library, background_audits=background_audits)
    played = pod.play()
    report = {"directory": str(directory.path), "seed": seed, "turns": _turns(played), "stopped": played["stopped"],
              "deck_issues": [issue.message for issue in issues], "metrics": metrics(table), "usage": played["usage"],
              "wall_seconds": played["wall_seconds"], "journal": played["journal"]}
    directory.write("report.json", report)
    directory.write("report.md", render(report, deck))
    return report


def _turns(played: dict) -> list[dict]:
    """The pilot's wakes as the goldfish report tells them: each with the pilot's own count of its turns, and the audit of
    its table turn on the last wake of that turn."""
    entries = [{"turn": 0 if wake["kind"] == "mulligan" else (wake["turn"] + 1) // 2, "table_turn": wake["turn"], "kind": wake["kind"],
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
    for event in table.events:
        if event["seat"] != PILOT or event["turn"] % 2 == 0:
            continue
        row = by_turn.setdefault((event["turn"] + 1) // 2, {"lands": 0, "spells": [], "attacked": False, "warnings": 0})
        row["warnings"] += len(event["lints"])
        if event["tool"] == "play_land":
            row["lands"] += 1
        elif event["tool"] == "cast":
            row["spells"].append(re.sub(r"^.*? casts (.*?) from .*$", r"\1", event["public"][0]))
        elif event["tool"] == "declare_attackers" and event["args"].get("attacks"):
            row["attacked"] = True
    game = table.game
    pilot, fish = game.seats[PILOT], game.seats[GOLDFISH]
    return {"turns": by_turn, "goldfish_life": fish.life, "pilot_life": pilot.life, "cards_in_hand": len(pilot.hand),
            "permanents": sum(1 for i in game.battlefield if game.objects[i].controller == PILOT),
            "commander_casts": pilot.commander_casts, "mulligans": pilot.mulligans}


def render(report: dict, deck) -> str:
    m = report["metrics"]
    lines = [f"# Goldfish: {' + '.join(c.name for c in deck.commanders)}", "",
             f"Seed {report['seed']}. Mulligans: {m['mulligans']}. After the last turn: Goldfish at {m['goldfish_life']} life, "
             f"{m['permanents']} permanents, {m['cards_in_hand']} cards in hand. Commander casts: {m['commander_casts'] or 'none'}.",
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
