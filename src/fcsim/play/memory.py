"""What a seat remembers of each opponent between wakes, kept by the driver from the journal, with no model.

Every wake is a new session, and all a pilot carried from one to the next was a kilobyte of its own notes: who had
countered whose spell, who had been attacking whom, what was promised at the table, each lived only if the pilot had
thought to write it down, and cost it words to keep. The journal has all of it. This module reads, for one seat, what
each opponent has done that bears on how to play against them, and says it in a few lines.

Only two things are read: what every player was told (an event's public lines, the public amounts of combat) and what
this seat alone was told (its own private lines). A card another player holds is named only if the table showed it to
this seat; a spell cast face down is whatever its public line called it. tests/test_memory.py holds the result to that.
"""

from __future__ import annotations

import re

from ..table import Table

_AIMED = ("cast", "activate", "add_trigger")
_SPELL = {"cast": re.compile(r" casts (.+?) from "), "activate": re.compile(r" activates (.+?):"), "add_trigger": re.compile(r"\((.+?)\):")}
_KEPT = 4  # of each kind of thing, the most recent few: the briefing is read at every wake


def _mine(text: str, me: str) -> str:
    """A public line's names as the seat reading it would say them."""
    return re.sub(rf"\b{re.escape(me)}\b", "you", text.replace(f"({me})", "(yours)"))


def _whom(line: str, args: dict) -> str:
    """Whom a public line says a spell or ability was aimed at: what follows "targeting", up to how it was paid for."""
    rest = line.split(" targeting ", 1)[1] if " targeting " in line else ""
    note = str((args.get("payment") or {}).get("note") or "")
    for cut in (", tapping ", ", spending ", *([f", {note}"] if note else []), ", to resolve by ", " (allowed by ", " ["):
        rest = rest.split(cut)[0]
    return rest.rstrip(".")


def opponents(table: Table, seat: int) -> list[str]:
    """A few lines for each opponent still in the game: commander casts, combat damage dealt and to whom, what they aimed
    at other players' things, the cards of their hand this seat has seen, and what was said between them and this seat."""
    game, gone = table.game, table.undone(table.events)
    names = [s.name for s in game.seats]
    me = names[seat]
    hits: dict[tuple[int, int], list[int]] = {}      # (attacker's seat, defender's seat) -> [combat damage dealt, attacks made]
    aimed: dict[int, list[str]] = {}
    said: dict[int, list[str]] = {}
    seen: dict[int, list[str]] = {}
    for event in table.events:
        actor, tool, args = event["seat"], event["tool"], event["args"]
        if event["n"] in gone or actor is None:
            continue
        when = f"turn {event['turn']}"
        if tool == "declare_attackers":
            for attack in args.get("attacks") or []:
                if isinstance(attack.get("target"), dict) and attack["target"].get("seat") is not None:
                    hits.setdefault((actor, attack["target"]["seat"]), [0, 0])[1] += 1
        elif tool == "combat_damage":
            for dealt in args.get("assignments") or []:
                if isinstance(dealt.get("target"), dict) and dealt["target"].get("seat") is not None:
                    hits.setdefault((actor, dealt["target"]["seat"]), [0, 0])[0] += int(dealt.get("amount") or 0)
        elif tool in _AIMED and args.get("targets") and event["public"] and actor != seat:
            what, whom = _SPELL[tool].search(event["public"][0]), _whom(event["public"][0], args)
            # Only what was aimed at somebody else: an Equipment moved onto its owner's creature is nobody's grievance.
            at_another = any(t.get("seat") not in (None, actor) or "item" in t for t in args["targets"] if isinstance(t, dict)) \
                or any(f"({name})" in whom for name in names if name != names[actor])
            if what and whom and at_another:
                aimed.setdefault(actor, []).append(f"{when}, {what[1]} at {_mine(whom, me)}")
        elif tool == "say" and event["public"]:
            to = [s for s in args.get("to") or [] if isinstance(s, int)]
            words = " ".join(str(args.get("text", "")).split())[:160]
            if actor != seat and (not to or seat in to):
                said.setdefault(actor, []).append(f"{when}, to {'you' if seat in to else 'the table'}: \"{words}\"")
            for other in to if actor == seat else []:
                said.setdefault(other, []).append(f"{when}, you to them: \"{words}\"")
        for line in event["private"].get(str(seat), []):  # what only this seat was shown, where it is about another player
            for other, name in enumerate(names):
                if other != seat and re.search(rf"\b{re.escape(name)}\b", line):
                    seen.setdefault(other, []).append(f"{when}, {line}")
    view = table.view(seat)
    lines = []
    for other in game.seats:
        if other.index == seat or other.status != "alive":
            continue
        parts = []
        casts = sum(other.commander_casts.values())
        if casts:
            parts.append(f"has cast their commander {casts} time(s)")
        dealt = [f"{damage} to {'you' if defender == seat else names[defender]} in {attacks} attack(s)"
                 for (attacker, defender), (damage, attacks) in sorted(hits.items()) if attacker == other.index]
        if dealt:
            parts.append("combat damage dealt: " + ", ".join(dealt))
        known = [card.get("name") for card in view["seats"][other.index]["hand"].get("known", []) if card.get("name")]
        if known:
            parts.append("in their hand, as you have seen: " + ", ".join(known))
        for label, found in (("aimed at others", aimed), ("you alone saw", seen), ("said", said)):
            if found.get(other.index):
                parts.append(f"{label}: " + "; ".join(found[other.index][-_KEPT:]))
        lines.append(f"- {other.name}: " + (". ".join(parts) + "." if parts else "nothing of note yet."))
    return lines
