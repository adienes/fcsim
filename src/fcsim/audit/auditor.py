"""The auditor: a non-playing agent that checks what just happened at the table against the rules.

It is given public information only: the table before and after, the log of what was done,
and oracle text and official rulings for the cards involved. It is rebuilt for every call.
What it is told and the form of its answers are in `prompts`; how it reads the table, in `tabletext`.
"""

from __future__ import annotations

from ..agents import Reply
from ..cards import CardDatabase
from ..table import Table
from .prompts import CHARACTERISTICS_SYSTEM, COMPUTED_SCHEMA, DESCRIBE_SCHEMA, DESCRIBE_SYSTEM, SERIOUS, SYSTEM, VERDICT_SCHEMA
from .tabletext import card_reference, describe, names

# The calls by which a player uses a card, as against moving one: the cards these name are the ones whose rulings matter.
_USES = ("cast", "play_land", "activate", "add_trigger", "skip_trigger", "pass_priority", "dispute", "contest")


def reference(table: Table, view: dict, database: CardDatabase, since_event: int, until_event: int | None = None,
              before_names: list[str] = (), also: str = "") -> str:
    """The cards a reader of this stretch of play needs, and no more. With rulings: every card the record shows being used
    (cast, played, activated, triggered, or named in `also`), what is on the stack, and each permanent that arrived this
    turn. Text alone: the rest of the battlefield, the command zones, and a card the record only moves (milled, discarded,
    sacrificed). A card in a graveyard or in exile that nothing in the record names is left out: six rulings for each of
    177 such cards were half of a 27,000-token prompt."""
    gone = table.undone(table.events)
    events = [e for e in table.events[since_event:until_event] if e["n"] not in gone]
    used = also + "\n".join(line for e in events if e["tool"] in _USES for line in e["public"])
    moved = "\n".join(line for e in events for line in e["public"])
    known = list(dict.fromkeys(name for name in [*before_names, *names(view)] if name))
    involved = {name for name in known if name in used} | {item["source"] for item in view["stack"]} \
        | ({view["resolving"]["source"]} if view.get("resolving") else set()) | {obj.get("name") for obj in view["battlefield"] if obj.get("entered_this_turn")}
    there = [obj.get("name") for obj in view["battlefield"]] + [obj.get("name") for seat in view["seats"] for obj in seat["command"]]
    plain = card_reference([name for name in [*there, *(n for n in known if n in moved)] if name and name not in involved], database, rulings_per_card=0)
    return (card_reference([name for name in involved if name], database) or "(none)") + (f"\n\nOTHER CARDS (text only)\n{plain}" if plain else "")


def materials(table: Table, before: str, since_event: int, database: CardDatabase, before_names: list[str],
              until_event: int | None = None, *, incomplete: dict[str, str] | None = None) -> str:
    """The prompt for one audit: the table before, what was done, the table after, the cards."""
    after_view = table.view(None)
    rulings = [f"- (turn {r['turn']}) {r['text']}" for r in table.game.rulings]
    # A turn audited in two stretches (one before a player was removed, one after) had its second read without its first: the
    # auditor saw a spell resolve, never saw its copy trigger go on the stack, and reported the trigger missed. It was put on
    # the stack a second time and three players lost 9 life they did not owe.
    turn = table.events[since_event]["turn"] if since_event < len(table.events) else None
    began = next((e["n"] for e in table.events if e["turn"] == turn), since_event) if turn else since_event
    earlier = record(table, began, since_event)[-80:] if began < since_event else []
    return "\n\n".join([
        *(["RULINGS ALREADY MADE IN THIS GAME\n" + "\n".join(rulings)] if rulings else []),
        *(["EARLIER THIS TURN (audited already; not yours to judge)\n" + "\n".join(earlier)] if earlier else []),
        "THE TABLE BEFORE\n" + before,
        "WHAT WAS DONE\n" + "\n".join(record(table, since_event, until_event)),
        "THE TABLE NOW\n" + describe(after_view, database, incomplete),
        "CARDS\n" + reference(table, after_view, database, since_event, until_event, before_names, also="\n".join(earlier) + "\n"),
        "Audit the record. Judge only the events listed under WHAT WAS DONE."])


def record(table: Table, since_event: int, until_event: int | None = None) -> list[str]:
    """The public record of a stretch of play, as the auditor and the judge read it."""
    lines, passing = [], []

    def flush_passes() -> None:
        if passing:  # a run of passes is one line: who passed matters, a line each does not
            lines.append(f"events {passing[0][0]}-{passing[-1][0]} (during {passing[-1][2]}): "
                          + ", ".join(dict.fromkeys(name for _, name, _ in passing)) + " passed priority.")
            passing.clear()

    gone = table.undone(table.events)
    for event in table.events[since_event:until_event]:
        if event["n"] in gone or (not event["public"] and not event["lints"]) or event["tool"] in ("setup", "mulligan", "keep", "write_notes"):
            continue  # the table's own bookkeeping, private notes, and the mulligans it enforces itself
        if event["tool"] == "pass_priority" and not event["lints"] and len(event["public"]) <= 1:
            passing.append((event["n"], table.game.seats[event["seat"]].name, event["step"]))
            continue
        flush_passes()
        actor = table.game.seats[event["seat"]].name if event["seat"] is not None else "the table"
        lines.append(f"event {event['n']} ({actor}, {event['tool']}, during {event['step']}): " + " ".join(event["public"] + event.get("judged", [])))
        lines += [f"    table warning: {lint}" for lint in event["lints"]]
    flush_passes()
    return lines


class Auditor:
    def __init__(self, runner, database: CardDatabase, *, context: str = ""):
        """`context` says what kind of game this is, where that changes a ruling."""
        self.runner, self.database, self.context = runner, database, context

    def snapshot(self, table: Table) -> tuple[str, list[str], int]:
        """Take this before the actions to be audited: the board, its card names, the next event number."""
        view = table.view(None)
        return describe(view, self.database), names(view), len(table.events)

    def audit(self, table: Table, snapshot: tuple[str, list[str], int], until_event: int | None = None, *, note: str = "",
              incomplete: dict[str, str] | None = None) -> tuple[dict, Reply]:
        """`note` says what the driver is about to do once the audit is over, so that it is not reported as left undone.
        `incomplete` is `describe`'s: the permanents whose hooks are to be written again, by handle."""
        return self.ask(self.prompt(table, snapshot, until_event, note=note, incomplete=incomplete))

    def prompt(self, table: Table, snapshot: tuple[str, list[str], int], until_event: int | None = None, *, note: str = "",
               incomplete: dict[str, str] | None = None) -> str:
        """Everything the audit reads, as the table stands now. Built on the caller's thread: the card database is not for
        several threads at once, and the table goes on changing while a deferred audit is asked."""
        before, names, since = snapshot
        return ((f"ABOUT THIS GAME\n{self.context}\n\n" if self.context else "") + (f"WHY YOU ARE ASKED NOW\n{note}\n\n" if note else "")
                + materials(table, before, since, self.database, names, until_event, incomplete=incomplete))

    def ask(self, prompt: str) -> tuple[dict, Reply]:
        """The audit's model call, on any thread."""
        reply = self.runner.ask(SYSTEM, prompt, schema=VERDICT_SCHEMA)
        verdict = reply.data
        serious = [f for f in verdict.get("findings", []) if f.get("kind") in SERIOUS]
        verdict["verdict"] = "findings" if serious else "ok"  # the findings decide, whatever the label says
        return verdict, reply

    def describe(self, names: list[str]) -> tuple[dict[str, list[dict]], Reply]:
        """Hooks for these cards, written outside any game: by card name, each hook as the hook library keeps it, with the
        permanent's controller as "its controller". A card the auditor left out is not in the answer."""
        reply = self.runner.ask(DESCRIBE_SYSTEM, "CARDS\n" + card_reference(names, self.database, rulings_per_card=3)
                                + "\n\nWrite the hooks for each of these cards: " + "; ".join(names) + ".", schema=DESCRIBE_SCHEMA)
        asked, found = set(names), {}
        for entry in (reply.data or {}).get("cards") or []:
            if isinstance(entry, dict) and entry.get("name") in asked:
                found[entry["name"]] = [{"controller": "its controller", **{k: ("its controller" if k in ("seat", "whose") and v == "you" else v)
                                                                             for k, v in hook.items()}}
                                        for hook in entry.get("hooks") or [] if isinstance(hook, dict)]
        return found, reply

    def characteristics(self, table: Table) -> tuple[list[dict], Reply]:
        """Current power and toughness only, for the moment before blocks: audits are a turn apart,
        and what was cast this turn has changed the numbers since the last one."""
        view, turn = table.view(None), table.game.turn.number
        done = [f"[{e['step']}] " + " ".join(e["public"]) for e in table.events
                if e["turn"] == turn and e["public"] and e["tool"] not in ("pass_priority", "say")]
        reply = self.runner.ask(CHARACTERISTICS_SYSTEM, "\n\n".join([
            "THE TABLE NOW\n" + describe(view, self.database), "THIS TURN SO FAR\n" + ("\n".join(done) or "(nothing)"),
            "CARDS\n" + card_reference([o.get("name") for o in view["battlefield"] if o.get("name")], self.database, rulings_per_card=3),
            "Work out the creatures' current power and toughness."]), schema=COMPUTED_SCHEMA)
        return list((reply.data or {}).get("computed") or []), reply
