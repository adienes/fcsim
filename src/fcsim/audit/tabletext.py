"""The table as text: a view written out for whoever reads a board, and the cards on it with their text.

The auditor and the judge read the public view this way, and a player's briefing its own. Shorter than the view's JSON,
and with what is printed on each permanent beside what the table knows of it.
"""

from __future__ import annotations

from ..cards import CardDatabase
from ..table import ledger


def _object_line(obj: dict, names: dict[str, str], combat: dict[str, str], database: CardDatabase | None = None) -> str:
    parts = [obj.get("name", "a face-down permanent") + f" [{obj['handle']}]"]
    card = database.find(obj["name"]) if database is not None and obj.get("name") and not obj.get("token") else None
    if card is not None:  # what is printed on it, so nobody has to look the card up to read the board
        face = card.front
        if card.layout == "modal_dfc" and (land := card.land_face) and obj.get("type_line") == land.type_line:
            face = land
        parts.append(face.type_line + (f" {face.power}/{face.toughness} printed" if face.power is not None else ""))
    if obj.get("computed"):
        now = obj["computed"]
        parts.append(f"NOW {now['power']}/{now['toughness']} ({now['because']}; worked out {now['as_of']})")
    token = obj.get("token")
    if token:
        parts.append("token " + ", ".join(f"{k}: {v}" for k, v in token.items() if k != "name"))
    parts += [word for word, on in (("tapped", obj.get("tapped")), ("arrived this turn", obj.get("entered_this_turn")),
                                    ("commander", obj.get("is_commander")), ("phased out", obj.get("phased_out")),
                                    ("transformed", obj.get("transformed"))) if on]
    if obj["handle"] in combat:
        parts.append(combat[obj["handle"]])
    if obj.get("counters"):
        parts.append("counters: " + ", ".join(f"{n} {kind}" for kind, n in obj["counters"].items()))
    if obj.get("level"):  # a Class's, which no counter shows: the table knows it once a level ability has resolved
        parts.append(f"level {obj['level']}")
    if obj.get("damage"):
        parts.append(f"{obj['damage']} damage marked")
    if obj.get("attached_to"):
        parts.append(f"attached to {names.get(obj['attached_to'], 'something')} [{obj['attached_to']}]")
    parts += [f"note: \"{a['text']}\"" + (f" (until {a['expires']})" if a.get("expires") else "")
              for a in obj.get("annotations", [])]
    if obj.get("owner") != obj.get("controller"):
        parts.append(f"owned by seat {obj['owner']}")
    return "; ".join(parts)


def _elsewhere(obj: dict, zone: str) -> str:
    """A card in a command zone, a graveyard or exile: its name, with the counters and notes it carries there. A suspended
    card's time counters were in the view and not in this text, and a pilot asked to take one off had nowhere seen them.
    A commander in its command zone has its handle too: it is cast from there, and one pilot wrote "c?" for it."""
    carried = (["counters: " + ", ".join(f"{n} {kind}" for kind, n in obj["counters"].items())] if obj.get("counters") else []) \
        + [f"note: \"{a['text']}\"" for a in obj.get("annotations", [])]
    return obj.get("name", "a face-down card") + (f" [{obj['handle']}]" if zone == "command" and obj.get("handle") else "") + (f" ({'; '.join(carried)})" if carried else "")


def describe(view: dict, database: CardDatabase | None = None, incomplete: dict[str, str] | None = None) -> str:
    """A public view as text: shorter than the JSON and easier to read a board from. With a card
    database, each permanent shows its printed type line and power and toughness. `incomplete` names, by handle,
    the permanents whose hooks are known to be fewer than their card's triggers, and says what is missing."""
    incomplete = incomplete or {}
    seats = {seat["seat"]: seat for seat in view["seats"]}
    who = lambda index: f"{seats[index]['name']} (seat {index})"  # noqa: E731
    names = {obj["handle"]: obj.get("name", "a face-down permanent") for obj in view["battlefield"]}
    turn, pen = view["turn"], view["pen"]
    waiting = ", ".join(who(s) for s in pen["seats"]) or "nobody"
    lines = [f"Round {turn.get('round', '?')}, {who(turn['active'])}'s turn (table turn {turn['number']}). Step: {turn['step']}. "
             f"Lands played this turn: {turn['land_plays']}. The table is waiting for {waiting} "
             f"({pen.get('action') or pen.get('step') or pen['kind']})."]

    def target(t: dict) -> str:
        if "seat" in t:
            return who(t["seat"])
        return "a target that is gone" if t.get("gone") else f"{t.get('name') or 'an object'} [{t.get('object') or t.get('stack_item')}]"

    lines.append("Stack, top first:" if view["stack"] else "Stack: empty.")
    for item in [*reversed(view["stack"])] + ([view["resolving"]] if view.get("resolving") else []):
        label = " (resolving now)" if item is view.get("resolving") else ""
        aims = f" targeting {', '.join(target(t) for t in item['targets'])}" if item["targets"] else ""
        extra = "".join(f"; {key}: {item[key]}" for key in ("x", "modes", "payment") if item.get(key))
        lines.append(f"  - [{item['handle']}] {item['kind']} {item['source']} controlled by {who(item['controller'])}"
                     f"{aims}{label}{(': ' + item['text']) if item['text'] else ''}{extra}")

    combat = {a["attacker"]: f"attacking {target(a['target'])}" for a in turn["attackers"]}
    combat |= {b["blocker"]: f"blocking {names.get(b['attacker'], 'an attacker')} [{b['attacker']}]" for b in turn["blockers"]}
    for index, seat in seats.items():
        extras = [f"{n} {kind} counters" for kind, n in seat["counters"].items()]
        extras += [f"{n} commander damage from {source}" for source, n in seat["commander_damage"].items()]
        extras += [f"has cast {name} from the command zone {n} time(s)" for name, n in seat["commander_casts"].items()]
        extras += [f"mana pool: {seat['mana_pool']}"] if seat.get("mana_pool") else []
        lines.append(f"{who(index)}: {seat['status']}, {seat['life']} life, {seat['hand']['count']} cards in hand, "
                     f"{seat['library']['count']} in library" + "".join(f"; {e}" for e in extras) + ".")
        for zone in ("command", "graveyard", "exile"):
            if seat[zone]:
                order = " (top first)" if zone == "graveyard" else ""
                lines.append(f"  {zone}{order}: " + ", ".join(_elsewhere(o, zone) for o in seat[zone]))
        for zone in ("hand", "library"):
            if seat[zone].get("known"):
                lines.append(f"  revealed in {zone}: " + ", ".join(o.get("name", "?") for o in seat[zone]["known"]))
        mine = [obj for obj in view["battlefield"] if obj.get("controller") == index]
        lines.append("  controls, in order of arrival:" if mine else "  controls nothing.")
        # A permanent whose script is still waiting for a second opinion is not marked: the auditor describes it
        # again without seeing the first description, and only agreement makes the script trusted.
        unsure = {e.get("source") for e in view["ledger"] if e.get("script") and not e.get("scripted")}
        # Nor is one whose trigger, written as text alone, the table has failed to offer: The Wise Mothman's mill trigger was
        # missed four times in one game, each a finding and a late trigger, while the mark kept anyone from giving it a pattern.
        missed = {e.get("source") for e in view["ledger"] if e.get("missed")}
        described = {e.get("source") for e in view["ledger"] if e.get("kind") != "delayed"} - unsure - missed - set(incomplete)
        lines += [f"    - {_object_line(obj, names, combat, database)}" + (" (hooks written)" if obj["handle"] in described else "")
                  + (" (a trigger of this was missed: write its hooks again)" if obj["handle"] in missed else "")
                  + (f" (its hooks are incomplete, {incomplete[obj['handle']]}: write its hooks again)" if obj["handle"] in incomplete else "")
                  for obj in mine]
    effects = [e for e in view["ledger"] if e.get("kind") in ("static", "replacement")]
    if effects:
        def effect_line(e: dict) -> str:
            seat, text = who(e["controller"]), e.get("text", "")
            if "expires" in e and not e.get("source"):
                expires = e["expires"]
                until = who(expires["next_turn"]) + "'s next turn" if isinstance(expires, dict) else "end of turn"
                return f"  - {seat}: {text} (until {until})"
            line = f"  - {names.get(e.get('source'), 'a permanent')} [{e.get('source')}], {seat}: {text}"
            return line + (" (the table applies this to what it does by itself; in what a player carries out, it is the player's to apply)" if ledger.expressed(e) else "")

        lines = ["CONTINUOUS EFFECTS IN PLAY (they change what is printed on other cards, or what happens as it happens)",
                 *(effect_line(e) for e in effects), ""] + lines
    others = [e for e in view["ledger"] if e.get("kind") not in ("static", "replacement")]
    if others:
        lines.append("Ledger: " + "; ".join(f"{e.get('kind')}: {e.get('text', '')}" for e in others))
    lines += [f"Table warning: {warning}" for warning in view.get("warnings", [])]
    return "\n".join(lines)


def names(view: dict) -> list[str]:
    found = [obj.get("name") for obj in view["battlefield"]]
    found += [item["source"] for item in view["stack"]] + ([view["resolving"]["source"]] if view.get("resolving") else [])
    for seat in view["seats"]:
        found += [obj.get("name") for zone in ("command", "graveyard", "exile") for obj in seat[zone]]
    return [name for name in found if name]


def card_reference(names: list[str], database: CardDatabase, *, rulings_per_card: int = 6) -> str:
    lines = []
    for name in sorted(set(names)):
        card = database.find(name)
        if card is None:
            continue
        for face in card.faces:
            stats = f" {face.power}/{face.toughness}" if face.power is not None else \
                f" loyalty {face.loyalty}" if face.loyalty else ""
            lines.append(f"{face.name} {face.mana_cost} — {face.type_line}{stats}")
            lines += [f"    {text}" for text in card.reading(face)]  # a level's abilities gathered under the level: see `Card.reading`
        rulings = database.rulings(card)
        lines += [f"    ruling {r['date']}: {r['text']}" for r in (rulings[-rulings_per_card:] if rulings_per_card else [])]
    return "\n".join(lines)
