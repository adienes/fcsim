"""What a model at a seat reads: who it is, the game as its seat sees it, and the question."""

from __future__ import annotations

import re
import sys
from collections import Counter
from collections.abc import Iterable, Iterator

from .frames import choice_bounds, is_number_frame

PRIMER_MAX_CHARS = 12000
DECKLIST_MAX_CHARS = 8000


def build_system_prompt(seat_name: str, commanders: list[str], decklist_text: str = "", primer: str = "", *, advice: bool = True) -> str:
    """System prompt for a Forge-backed Commander pilot. Without `advice` it says how to answer and nothing of how to play."""
    parts = [
        f"You are piloting the Commander deck '{seat_name}' (commander: {', '.join(commanders)}) in a real {'4-player ' if advice else ''}"
        "Magic: The Gathering Commander game enforced by the MTG Forge rules engine.",
        "The engine handles all rules, triggers, stack resolution, and state-based actions automatically, and taps your mana "
        "sources for what you play; you are asked where that decides what else you can still play or what it costs you. Your sole job is to "
        "make strong strategic Magic decisions from the legal options provided.",
        *(["Play to win: prioritize curving out, hitting land drops, deploying your engine, protecting key "
           "permanents, assessing multiplayer threats, holding interaction for game-winning plays, and closing lethal."] if advice else []),
        "Each decision lists its legal options by index. Answer with the indices of the options you choose, as JSON "
        "matching the requested schema. Keep `why` to one concise sentence.",
        "Whenever you settle on a plan for this turn and the next ones, or change it, add `plan`: a sentence or two on what "
        "you mean to do and why. Your latest plan is shown to you with every later decision, so you need not keep it in "
        "your head; leave `plan` out while it still holds.",
    ]
    primer_clean = primer.strip()
    if primer_clean:
        if len(primer_clean) > PRIMER_MAX_CHARS:
            sys.stderr.write(
                f"[fcsim] warning: primer for '{seat_name}' truncated from {len(primer_clean)} to {PRIMER_MAX_CHARS} chars\n"
            )
        parts.append("\nDECK PRIMER:\n" + primer_clean[:PRIMER_MAX_CHARS])
    deck_clean = decklist_text.strip()
    if deck_clean:
        if len(deck_clean) > DECKLIST_MAX_CHARS:
            sys.stderr.write(
                f"[fcsim] warning: decklist for '{seat_name}' truncated from {len(deck_clean)} to {DECKLIST_MAX_CHARS} chars\n"
            )
        parts.append("\nYOUR DECKLIST:\n" + deck_clean[:DECKLIST_MAX_CHARS])
    return "\n\n".join(parts)


# The engine's trailing note on a trigger or log line of what set it off: "[Attacker: Grizzly Bears (12)]",
# "[Card: Flameshape (523), Activator: Gandalf, SpellAbility: Look at ...]".
_ENGINE_TAG = re.compile(r"\s*\[([A-Z][A-Za-z ]*): (.*)\]\s*$", re.S)
_TAGS_SAID = {"Card": "set off by", "Attacker": "attacker", "Number Attackers": "attackers", "Damage Source": "damage source",
              "Damaged": "damaged", "Amount": "amount"}


def clean_text(text: str, name: str = "") -> str:
    """Engine text as a player reads it: line breaks as spaces (Forge's texts carry a literal backslash-n), "CARDNAME" as
    the card's name, card ids dropped, and the engine's trailing note of what set a trigger off as a short aside, or
    nothing when it says only whose turn it is or that the card itself moved. Until 2026-12-19 all of it was shown raw."""
    text = text.replace("\\n", " ").replace("\n", " ")
    if name:
        text = text.replace("CARDNAME", name).replace("NICKNAME", name.split(",")[0])
    m = _ENGINE_TAG.search(text)
    if m:
        said = _TAGS_SAID.get(m.group(1))
        value = re.split(r", (?:Activator|SpellAbility|Cause): ", m.group(2), maxsplit=1)[0]
        value = value.replace("[", "").replace("]", "").strip()
        text = text[:m.start()].rstrip() + (f" ({said}: {value})" if said and value else "")
    text = re.sub(r"\[\[(.*?)\]\]", r"\1", text)
    return re.sub(r" \(\d{2,}\)", "", text)


def card_texts(state: dict) -> dict[str, str]:
    """What the cards on the table do, by name: every permanent's and commander's text, and that of the hidden cards the viewer
    knows, but for basic lands and the cards in the viewer's hand, which the prompt shows anyway. Until 2026-12-19 the pilot saw permanents by name only, and
    cards newer than its training were names it could not read."""
    in_hand = {c.get("name") for c in state.get("hand") or []}
    out: dict[str, str] = {}
    for p in state.get("players") or []:
        for c in [*(p.get("command_zone") or []), *(p.get("battlefield") or [])]:
            name, text = c.get("name") or "", c.get("text") or ""
            if name and text and name not in in_hand and "Basic" not in (c.get("types") or "") and name not in out:
                out[name] = clean_text(text, name)
    for name, text in (state.get("known_texts") or {}).items():
        if name not in in_hand and name not in out:
            out[name] = clean_text(text, name)
    return out


def _fmt_perm(p: dict) -> str:
    flags = []
    if p.get("is_commander"):
        flags.append("CMD")
    if p.get("power") is not None and p.get("toughness") is not None:
        flags.append(f"{p['power']}/{p['toughness']}")
    if p.get("tapped"):
        flags.append("tapped")
    if p.get("sick"):
        flags.append("sick")
    if p.get("keywords"):
        flags.append(", ".join(p["keywords"][:4]))
    if p.get("gained"):
        flags.append("also has: " + " ".join(f'"{clean_text(g, p["name"])}"' for g in p["gained"]))
    if p.get("lost_abilities"):
        flags.append("has lost its abilities")
    if p.get("counters"):
        flags.append(" ".join(f"{k}:{v}" for k, v in p["counters"].items()))
    if p.get("attached_to"):
        flags.append(f"attached to {p['attached_to']}")
    if p.get("equipped_by"):
        flags.append("equipped: " + ", ".join(p["equipped_by"]))
    if p.get("imprinted"):
        flags.append("imprinted: " + ", ".join(p["imprinted"]))
    if p.get("chosen_type"):
        flags.append(f"type={p['chosen_type']}")
    if p.get("chosen_color"):
        flags.append(f"color={p['chosen_color']}")
    if p.get("class_level"):
        flags.append(f"lvl {p['class_level']}")
    if p.get("named_cards"):
        flags.append("named: " + ", ".join(p["named_cards"]))
    if p.get("goaded_by"):
        flags.append(f"goaded by {p['goaded_by']}: attacks each combat, a player other than {p['goaded_by']} if it can")
    suffix = f" ({'; '.join(flags)})" if flags else ""
    return f"{p['name']}{suffix}"


def _alike(lines: list[str]) -> list[str]:
    """The lines with each that repeats said once, counted, in the order first met: a board of 1,800 Scute Swarms is one
    entry, not 1,800."""
    return [line if n == 1 else f"{line} x{n}" for line, n in Counter(lines).items()]


def _runs(lines: list[str]) -> list[tuple[int, int, str]]:
    """Each run of equal lines as (first place, last place, line), places from 1."""
    out: list[tuple[int, int, str]] = []
    for i, line in enumerate(lines, 1):
        if out and out[-1][2] == line:
            out[-1] = (out[-1][0], i, line)
        else:
            out.append((i, i, line))
    return out


def _short_gy_type(types_str: str) -> str:
    """Compact primary card type label for graveyard entries (empty for lands)."""
    if not types_str or "Land" in types_str:
        return ""
    for primary in ("Instant", "Sorcery", "Planeswalker", "Creature", "Artifact", "Enchantment", "Battle"):
        if primary in types_str:
            return primary
    return types_str.split("—")[0].strip()


def _fmt_gy_entry(entry: dict) -> str:
    name = entry.get("name", "")
    kind = _short_gy_type(entry.get("types", ""))
    if not kind:
        return name
    mv = entry.get("mana_value")
    return f"{name} ({kind}, mv {mv})" if mv is not None else f"{name} ({kind})"


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _fmt_known_library(known: list[dict]) -> str:
    """Known library cards by place: from the top down, then from the bottom up."""
    top = sorted((k for k in known if "from_top" in k), key=lambda k: k["from_top"])
    bottom = sorted((k for k in known if "from_bottom" in k), key=lambda k: k["from_bottom"])
    said = [f"{'top' if k['from_top'] == 1 else _ordinal(k['from_top']) + ' from the top'}: {k['name']}" for k in top]
    said += [f"{'bottom' if k['from_bottom'] == 1 else _ordinal(k['from_bottom']) + ' from the bottom'}: {k['name']}" for k in bottom]
    return "; ".join(said)


def _counted(names: Iterable[str]) -> str:
    return ", ".join(name if n == 1 else f"{name} x{n}" for name, n in Counter(names).items())


def _player(p: dict, you: bool) -> Iterator[str]:
    """What a player has where everyone sees it, and what this seat knows besides."""
    extra = []
    if "starting_life" in p:
        extra.append(f"starting life total was {p['starting_life']}")
    if p.get("counters"):
        extra.append("counters=" + ",".join(f"{k}:{v}" for k, v in p["counters"].items()))
    if p.get("commander_damage_taken"):
        extra.append("cmd_dmg=" + ",".join(f"{k}:{v}" for k, v in p["commander_damage_taken"].items()))
    if p.get("mana_pool"):
        extra.append(f"pool={p['mana_pool']}")
    head = [f"- {p['name']}{' (YOU)' if you else ''} [{'ALIVE' if p.get('alive') else 'OUT'}]: {p['life']} life", f"{p['hand_count']} in hand"]
    if "library_count" in p:
        head.append(f"{p['library_count']} in library")
    head.append(f"lands {p.get('lands_untapped', 0)}/{p.get('lands_total', 0)} untapped")
    if "mana_available" in p and p.get("alive"):
        head.append(f"can make {p['mana_available']} mana now")
    if n := p.get("extra_turns"):
        head.append(f"{n} extra turn{'s' if n > 1 else ''} to come")
    if extra:
        head.append("; ".join(extra))
    yield " | ".join(head)
    if not p.get("alive"):
        return
    if p.get("mana_sources"):
        yield "  Mana sources you can use now: " + "; ".join(_alike(p["mana_sources"]))
    if p.get("command_zone"):
        yield "  Command zone: " + "; ".join(f"{c['name']} ({c.get('mana_cost', '')}, cast {c.get('times_cast', 0)}x)" for c in p["command_zone"])
    if p.get("effects"):  # an emblem speaks to its owner
        yield "  Effects: " + "; ".join(re.sub("^Emblem: ", f'Emblem owned by {p["name"]} ("you" is {p["name"]}): ', clean_text(e)) for e in p["effects"])
    lands = [b for b in p.get("battlefield") or [] if "Land" in b.get("types", "")]
    if others := [b for b in p.get("battlefield") or [] if "Land" not in b.get("types", "")]:
        yield "  Board: " + "; ".join(_alike([_fmt_perm(b) for b in others]))
    if lands:
        ways = (("untapped", _counted(land["name"] for land in lands if not land.get("tapped"))), ("tapped", _counted(land["name"] for land in lands if land.get("tapped"))))
        yield "  Lands: " + " | ".join(f"{how}: {names}" for how, names in ways if names)
    if graveyard := p.get("graveyard_details"):
        count = p.get("graveyard_count", len(graveyard))
        yield f"  Graveyard ({count}{', the latest 16' if count > 16 else ''}): " + ", ".join(_fmt_gy_entry(g) for g in graveyard[-16:])
    if p.get("exile"):  # sent all along, shown since 2026-12-19: suspended cards, what Surge to Victory exiled
        yield f"  Exile ({len(p['exile'])}): " + ", ".join(p["exile"])
    # What this seat has seen of the player's hidden cards (the bridge's SeatMemory), whatever its conversation keeps
    if p.get("known_library"):
        yield f"  {'Your' if you else 'Their'} library, cards you know: " + _fmt_known_library(p["known_library"])
    if p.get("known_hand"):
        yield "  In their hand, cards you know: " + ", ".join(p["known_hand"])


def _card(c: dict) -> str:
    """A card as one reads it; of a split, adventure or double-faced card, each face with its own cost and text."""
    owner = f" (owned by {c['owner']})" if c.get("owner") else ""
    if c.get("faces"):
        return " // ".join(f"{f['name']} {f.get('mana_cost', '')} [{f.get('types', '')}] — {clean_text(f.get('oracle_text', ''), f['name'])}" for f in c["faces"]) + owner
    size = f" {c['power']}/{c['toughness']}" if "power" in c else ""
    text = f" — {clean_text(c['oracle_text'], c['name'])}" if c.get("oracle_text") else ""
    return f"{c['name']} {c.get('mana_cost', '')} [{c.get('types', '')}{size}]{owner}{text}"


def _on_the_stack(item: dict) -> str:
    said = item.get("text") or item.get("description") or ""  # a spell: its card's text; an ability: what it does
    targets = f" -> targets: {', '.join(item['targets'])}" if item.get("targets") else ""
    return f"{item.get('controller')}'s {item.get('source')}: {clean_text(said, item.get('source') or '')}{targets}"


def _attack(a: dict) -> str:
    blocks = (f" blocked by {', '.join(a['blockers'])}" if a.get("blockers")
              else " (blocked; its blockers have left combat)" if a.get("blocked") else " (unblocked)")
    return f"  {a['controller']}'s {a['attacker']} ({a['power']}/{a['toughness']}) -> {a['defender']}{blocks}"


def format_state(state: dict, card_text: dict[str, str] | None = None) -> str:
    """The game as its viewer sees it, in as few words as say it all. `card_text`, what the cards not yet described to
    this pilot do, follows the players."""
    lines = [f"ROUND {state.get('round', 0)} (table turn {state.get('turn', 0)}) | PHASE: {state.get('phase')} | ACTIVE: "
             f"{state.get('active_player')}{' (an extra turn)' if state.get('extra_turn') else ''} | YOU: {state.get('viewer')}"]

    def section(title: str, body: Iterable[str]) -> None:
        lines.extend(["\n" + title, *body])

    section("PLAYERS (from you on, in turn order):", (line for p in state.get("players", []) for line in _player(p, p["name"] == state.get("viewer"))))
    if card_text:
        section("CARD TEXT (what these cards on the table do; each is shown once in this conversation, so earlier messages have the rest):",
                (f"  {name}: {text}" for name, text in card_text.items()))
    hand = state.get("hand") or []
    section(f"YOUR HAND ({len(hand)}):", (f"  [{i}] {_card(c)}" for i, c in enumerate(hand)))
    if exiled := state.get("playable_exile"):
        section(f"PLAYABLE FROM EXILE ({len(exiled)}):", (f"  - {_card(c)}" for c in exiled))
    if stack := state.get("stack"):
        section("STACK (top first):", (f"  {first}. {said}" if first == last else f"  {first}-{last}. ({last - first + 1} alike) {said}"
                                       for first, last, said in _runs([_on_the_stack(item) for item in stack])))
    if combat := state.get("combat"):
        section("COMBAT:", _alike([_attack(a) for a in combat]))
    if log := state.get("recent_log"):  # since this seat's last question
        section("RECENT EVENTS:", (f"  - {said}" + (f" (x{last - first + 1})" if last > first else "")
                                   for first, last, said in _runs([clean_text(entry) for entry in log])[-30:]))
    return "\n".join(lines)


# Option keys the renderer does not print as facts: the label says it, or it is for code (ids, groups, kinds).
_NOT_FACTS = frozenset({"index", "label", "text", "group", "id", "card_id", "defender_id", "attacker_id", "action", "kind",
                        "decline", "value", "copies", "by_hand", "write"})


def _fmt_fact(key: str, value: object) -> str:
    shown = "yes" if value is True else "no" if value is False else value
    return f"{key.replace('_', ' ')} {shown}"


# The card an option plays: "Cast Flame of Anor {1}{U}{R}", "Activate Breya, Etherium Shaper: {2}, Sacrifice ...",
# "Activate Reassembling Skeleton from graveyard: ...".
_PLAYS = re.compile(r"(?:Cast|Activate|Play) (.+?)(?=: | \{| from | with | \(|$)")


def _fmt_option(o: dict, name: str = "") -> str:
    # among plays each option has its own card: until 2026-12-22 a Breya's ability read "NICKNAME deals 3 damage"
    if not name and (played := _PLAYS.match(o["label"])):
        name = played[1]
    line = f"  [{o['index']}] {clean_text(o['label'], name)}"
    facts = [_fmt_fact(k, v) for k, v in o.items() if k not in _NOT_FACTS and v is not None and v != ""]
    if facts:
        line += f" ({'; '.join(facts)})"
    if o.get("text"):
        line += f" — {clean_text(o['text'], name)}"
    return line


def _answer_rule(frame: dict) -> str:
    if is_number_frame(frame):
        return f"ANSWER: `number`, an integer from {frame['number_min']} to {frame['number_max']}."
    if frame.get("groups"):
        return "ANSWER: `choices`, exactly one option index from each group."
    lo, hi = choice_bounds(frame)
    if lo == hi:
        how = "exactly one option index" if lo == 1 else f"exactly {lo} option indices"
    else:
        how = f"{lo} to {hi} option indices"
    notes = []
    if frame.get("repeats") and any("copies" in o for o in frame.get("options") or []):
        notes.append("an option marked (n copies) may appear up to n times, each a different copy; any other at most once")
    elif frame.get("repeats"):
        notes.append("an index may appear more than once")
    elif hi > 1:
        notes.append("each at most once")
    if frame.get("ordered"):
        notes.append("in the order they are carried out")
    return f"ANSWER: `choices`, {how}" + (f" ({'; '.join(notes)})" if notes else "") + "."


def format_decision_prompt(frame: dict, card_text: dict[str, str] | None = None, plan: dict | None = None) -> str:
    """The user prompt for one decision: the state, the seat's latest plan, then the engine's options by index and how many
    to choose."""
    lines = [format_state(frame.get("state") or {}, card_text), ""]
    if frame.get("acting_for"):
        other, own = frame["acting_for"], frame["seat_name"]
        lines[0] = (f"YOU ARE {own}, AND YOU CONTROL {other}: you make {other}'s decisions for now. Below, \"you\" and \"your\" are {other}, "
                    f"as {other} sees the game; your own hand is under {own}. Choose what is best for {own}.\n\n") + lines[0]
    if plan and plan.get("text"):
        lines += [f"YOUR PLAN (as you wrote it in round {plan.get('round', '?')}): {plan['text']}", ""]
    name = frame.get("source") or ""
    source = f" (source: {name})" if name else ""
    lines.append(f"DECISION: {clean_text(frame.get('title') or frame.get('decision', ''), name)}{source}")
    if frame.get("description"):
        lines.append(clean_text(frame["description"], name))
    options = frame.get("options") or []
    if frame.get("groups"):
        by_group: dict[int, list[dict]] = {}
        for o in options:
            by_group.setdefault(o.get("group", -1), []).append(o)
        lines.append("OPTIONS:")
        for g in frame["groups"]:
            lines.append(f"{g.get('label', '')}:")
            lines.extend(_fmt_option(o, name) for o in by_group.get(g["group"], []))
    elif options:
        lines.append("OPTIONS:")
        lines.extend(_fmt_option(o, name) for o in options)
    lines.append(_answer_rule(frame))
    return "\n".join(lines)
