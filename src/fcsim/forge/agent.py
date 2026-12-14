"""LLM player agent for MTG Forge decisions.

Translates Forge's structured decision frames into compact, high-signal prompts and strict JSON
schemas, calling any fcsim Runner (Claude Code, Codex, or scripted) with zero MCP/tool overhead.
"""

from __future__ import annotations

import json
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..agents import BudgetExceeded, LimitReached, Runner, RunnerError, seconds_until_reset

_SCHEMAS: dict[str, dict] = {
    "mulligan": {
        "type": "object",
        "additionalProperties": False,
        "required": ["keep", "why"],
        "properties": {
            "keep": {"type": "boolean"},
            "why": {"type": "string", "description": "One short sentence."},
        },
    },
    "mulligan_bottom": {
        "type": "object",
        "additionalProperties": False,
        "required": ["indices", "why"],
        "properties": {
            "indices": {"type": "array", "items": {"type": "integer"}},
            "why": {"type": "string"},
        },
    },
    "choose_action": {
        "type": "object",
        "additionalProperties": False,
        "required": ["action", "why"],
        "properties": {
            "action": {"type": "string", "enum": ["play", "pass", "pass_stack", "pass_until_my_turn", "float_mana", "loop"]},
            "index": {"type": ["integer", "null"], "description": "Option index when action is 'play'."},
            "steps": {
                "type": ["array", "null"],
                "items": {"type": "integer"},
                "description": "Ordered option indices to repeat each iteration when action is 'loop'.",
            },
            "repeat": {"type": ["integer", "null"], "description": "Iterations (1-100) when action is 'loop'."},
            "float_mana": {"type": ["boolean", "null"], "description": "When action is 'loop', float safe painless {T} mana sources before each iteration (default true)."},
            "why": {"type": "string", "description": "One short sentence."},
        },
    },
    "declare_attackers": {
        "type": "object",
        "additionalProperties": False,
        "required": ["attacks", "why"],
        "properties": {
            "attacks": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["attacker_id", "defender_id"],
                    "properties": {
                        "attacker_id": {"type": "integer"},
                        "defender_id": {"type": "integer"},
                    },
                },
            },
            "why": {"type": "string"},
        },
    },
    "declare_blockers": {
        "type": "object",
        "additionalProperties": False,
        "required": ["blocks", "why"],
        "properties": {
            "blocks": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["blocker_id", "attacker_id"],
                    "properties": {
                        "blocker_id": {"type": "integer"},
                        "attacker_id": {"type": "integer"},
                    },
                },
            },
            "why": {"type": "string"},
        },
    },
    "choose_targets": {
        "type": "object",
        "additionalProperties": False,
        "required": ["indices", "why"],
        "properties": {
            "indices": {"type": "array", "items": {"type": "integer"}},
            "why": {"type": "string"},
        },
    },
    "choose_modes": {
        "type": "object",
        "additionalProperties": False,
        "required": ["indices", "why"],
        "properties": {
            "indices": {"type": "array", "items": {"type": "integer"}},
            "why": {"type": "string"},
        },
    },
    "choose_cards": {
        "type": "object",
        "additionalProperties": False,
        "required": ["indices", "why"],
        "properties": {
            "indices": {"type": "array", "items": {"type": "integer"}},
            "why": {"type": "string"},
        },
    },
    "choose_entity": {
        "type": "object",
        "additionalProperties": False,
        "required": ["index", "why"],
        "properties": {
            "index": {"type": ["integer", "null"]},
            "why": {"type": "string"},
        },
    },
    "confirm": {
        "type": "object",
        "additionalProperties": False,
        "required": ["confirm", "why"],
        "properties": {
            "confirm": {"type": "boolean"},
            "why": {"type": "string"},
        },
    },
    "choose_number": {
        "type": "object",
        "additionalProperties": False,
        "required": ["number", "why"],
        "properties": {
            "number": {"type": "integer"},
            "why": {"type": "string"},
        },
    },
}


def build_system_prompt(seat_name: str, commanders: list[str], decklist_text: str = "", primer: str = "") -> str:
    """System prompt for a Forge-backed Commander pilot."""
    parts = [
        f"You are piloting the Commander deck '{seat_name}' (commander: {', '.join(commanders)}) in a real 4-player Magic: The Gathering Commander game enforced by the MTG Forge rules engine.",
        "The engine handles all rules, mana tapping, triggers, stack resolution, and state-based actions "
        "automatically. Your sole job is to make strong strategic Magic decisions from the legal options provided.",
        "Play to win: prioritize curving out, hitting land drops, deploying your engine, protecting key "
        "permanents, assessing multiplayer threats, holding interaction for game-winning plays, and closing lethal.",
        "Always return valid JSON matching the requested schema. Keep `why` to one concise sentence.",
    ]
    if primer.strip():
        parts.append("\nDECK PRIMER:\n" + primer.strip()[:3500])
    if decklist_text.strip():
        parts.append("\nYOUR DECKLIST:\n" + decklist_text.strip()[:3500])
    return "\n\n".join(parts)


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
    if p.get("counters"):
        flags.append(" ".join(f"{k}:{v}" for k, v in p["counters"].items()))
    if p.get("attached_to"):
        flags.append(f"attached to {p['attached_to']}")
    if p.get("equipped_by"):
        flags.append("equipped: " + ", ".join(p["equipped_by"]))
    suffix = f" ({'; '.join(flags)})" if flags else ""
    return f"{p['name']}{suffix}"


def format_state(state: dict) -> str:
    """Compact, human-readable board state optimized for minimal tokens and maximum clarity."""
    lines = [
        f"ROUND {state.get('round', 0)} (table turn {state.get('turn', 0)}) | PHASE: {state.get('phase')} | ACTIVE: {state.get('active_player')} | YOU: {state.get('viewer')}"
    ]
    lines.append("\nPLAYERS:")
    for p in state.get("players", []):
        status = "ALIVE" if p.get("alive") else "OUT"
        you = " (YOU)" if p["name"] == state.get("viewer") else ""
        extra = []
        if p.get("counters"):
            extra.append("counters=" + ",".join(f"{k}:{v}" for k, v in p["counters"].items()))
        if p.get("commander_damage_taken"):
            extra.append("cmd_dmg=" + ",".join(f"{k}:{v}" for k, v in p["commander_damage_taken"].items()))
        if p.get("mana_pool"):
            extra.append(f"pool={p['mana_pool']}")
        extra_str = f" | {'; '.join(extra)}" if extra else ""
        lib = f" | {p['library_count']} in library" if "library_count" in p else ""
        lines.append(
            f"- {p['name']}{you} [{status}]: {p['life']} life | {p['hand_count']} in hand{lib} | "
            f"lands {p.get('lands_untapped', 0)}/{p.get('lands_total', 0)} untapped{extra_str}"
        )
        if not p.get("alive"):
            continue
        cmds = p.get("command_zone") or []
        if cmds:
            lines.append(
                "  Command zone: " + "; ".join(f"{c['name']} ({c.get('mana_cost', '')}, cast {c.get('times_cast', 0)}x)" for c in cmds)
            )
        bf = p.get("battlefield") or []
        nonlands = [b for b in bf if "Land" not in b.get("types", "")]
        lands = [b for b in bf if "Land" in b.get("types", "")]
        if nonlands:
            lines.append("  Board: " + "; ".join(_fmt_perm(b) for b in nonlands))
        if lands:
            # Summarize lands compactly (untapped vs tapped counts by name)
            untapped_names: dict[str, int] = {}
            tapped_names: dict[str, int] = {}
            for ld in lands:
                bucket = tapped_names if ld.get("tapped") else untapped_names
                bucket[ld["name"]] = bucket.get(ld["name"], 0) + 1
            parts = []
            if untapped_names:
                parts.append("untapped: " + ", ".join(f"{k}" + (f" x{v}" if v > 1 else "") for k, v in untapped_names.items()))
            if tapped_names:
                parts.append("tapped: " + ", ".join(f"{k}" + (f" x{v}" if v > 1 else "") for k, v in tapped_names.items()))
            lines.append("  Lands: " + " | ".join(parts))
        gy = p.get("graveyard") or []
        if gy:
            lines.append(f"  Graveyard ({p.get('graveyard_count', len(gy))}): " + ", ".join(gy[-12:]))

    hand = state.get("hand") or []
    lines.append(f"\nYOUR HAND ({len(hand)}):")
    for i, c in enumerate(hand):
        pt = f" {c['power']}/{c['toughness']}" if "power" in c else ""
        text = f" — {c['oracle_text']}" if c.get("oracle_text") else ""
        lines.append(f"  [{i}] {c['name']} {c.get('mana_cost', '')} [{c.get('types', '')}{pt}]{text}")

    stack = state.get("stack") or []
    if stack:
        lines.append("\nSTACK (top first):")
        for idx, item in enumerate(stack, 1):
            lines.append(f"  {idx}. {item.get('controller')}'s {item.get('source')}: {item.get('description')}")

    combat = state.get("combat") or []
    if combat:
        lines.append("\nCOMBAT:")
        for atk in combat:
            blks = f" blocked by {', '.join(atk['blockers'])}" if atk.get("blockers") else " (unblocked)"
            lines.append(f"  {atk['controller']}'s {atk['attacker']} ({atk['power']}/{atk['toughness']}) -> {atk['defender']}{blks}")

    log = state.get("recent_log") or []
    if log:
        lines.append("\nRECENT EVENTS:")
        for entry in log[-12:]:
            lines.append(f"  - {entry}")

    return "\n".join(lines)


def format_decision_prompt(frame: dict) -> str:
    """Build the user prompt for a specific Forge decision frame."""
    decision = frame["decision"]
    header = format_state(frame["state"])
    lines = [header, ""]

    if decision == "mulligan":
        bottom = frame.get("cards_to_bottom_if_keep", 0)
        free_note = "Your first mulligan in Commander is free (draw 7, bottom 0)." if bottom == 0 else f"If you keep, you must put {bottom} card(s) on the bottom of your library."
        lines.append(
            f"DECISION: Opening hand mulligan. First player: {frame.get('first_player')}. {free_note}\n"
            "Should you keep this hand (keep=true) or mulligan (keep=false)?"
        )
    elif decision == "mulligan_bottom":
        lines.append(f"DECISION: Choose exactly {frame['count']} card index/indices from your hand to put on the bottom of your library:")
        for o in frame.get("options", []):
            lines.append(f"  [{o['index']}] {o['name']} {o.get('mana_cost', '')} [{o.get('types', '')}]")
    elif decision == "choose_action":
        if frame.get("is_my_main"):
            lines.append("DECISION: Your main phase (stack empty). Choose one legal action (`action='play'` with `index`), or `action='pass'` to move to the next phase.")
        elif frame["state"].get("is_your_turn"):
            lines.append("DECISION: Priority on your turn. Choose `action='play'` with `index`, `action='pass'`, or `action='pass_stack'` to let the current stack resolve.")
        else:
            lines.append(
                "DECISION: Priority on an opponent's turn. Choose `action='play'` with `index` to respond, "
                "`action='pass'` to pass once, `action='pass_stack'` to let the current stack resolve, or "
                "`action='pass_until_my_turn'` if you have no interaction you want to cast until your next turn (the engine still wakes you if targeted or on a big spell turn)."
            )
        lines.append(
            "COMBO SHORTCUT: Use `action='float_mana'` to tap safe painless {T} mana sources into your pool. "
            "To run a deterministic combo loop (e.g. Basalt Monolith+Forensic Gadgeteer, Sands of Time+copier+Vohar) "
            "through real Forge rules without spending dozens of turns, use `action='loop'` with `steps=[indices]`, "
            "`repeat=N` (1-100), and `float_mana=true` (auto-aborts immediately if an opponent responds)."
        )
        lines.append("LEGAL ACTIONS:")
        for o in frame.get("options", []):
            zone_tag = f" [from {o['zone']}]" if o.get("zone") and o["zone"] != "Hand" else ""
            cost_tag = f" {o['mana_cost']}" if o.get("mana_cost") and o["mana_cost"] != "no cost" else ""
            lines.append(f"  [{o['index']}] ({o['kind']}) {o['card']}{cost_tag}{zone_tag} — {o.get('description', '')}")
    elif decision == "declare_attackers":
        lines.append("DECISION: Declare attackers. Return `attacks` as a list of `{attacker_id, defender_id}` pairs (or `[]` to attack with nothing).")
        lines.append("LEGAL ATTACKERS:")
        for a in frame.get("attackers", []):
            lines.append(f"  id={a['id']}: {_fmt_perm(a)}")
        lines.append("DEFENDERS:")
        for d in frame.get("defenders", []):
            if d.get("kind") == "player":
                lines.append(f"  id={d['id']}: {d['name']} ({d['life']} life, {d.get('untapped_creatures', 0)} untapped creatures)")
            else:
                lines.append(f"  id={d['id']}: Planeswalker {d['name']} (controller: {d.get('controller')}, loyalty: {d.get('loyalty')})")
    elif decision == "declare_blockers":
        lines.append("DECISION: Declare blockers. Return `blocks` as a list of `{blocker_id, attacker_id}` pairs (or `[]` for no blocks).")
        lines.append("INCOMING ATTACKERS:")
        for a in frame.get("incoming_attackers", []):
            lines.append(f"  id={a['id']}: {_fmt_perm(a)} attacking {a.get('attacking')}")
        lines.append("ELIGIBLE BLOCKERS:")
        for b in frame.get("blockers", []):
            lines.append(f"  id={b['id']}: {_fmt_perm(b)} (can block attacker ids: {b.get('can_block_ids')})")
    elif decision == "choose_targets":
        lines.append(f"DECISION: Choose {frame['min']} to {frame['max']} target index/indices for {frame.get('source')} ({frame.get('description')}):")
        for c in frame.get("candidates", []):
            if c.get("kind") == "player":
                extra = f" ({c.get('life')} life)"
            elif c.get("kind") == "stack_ability":
                extra = f" [stack: {c.get('controller')}'s {c.get('description')}]"
            else:
                extra = f" [{c.get('controller')}'s {c.get('zone')}, {c.get('types')}]"
            lines.append(f"  [{c['index']}] {c['name']}{extra}")
    elif decision == "choose_modes":
        lines.append(f"DECISION: Choose {frame['min']} to {frame['max']} mode index/indices for {frame.get('source')}:")
        for m in frame.get("modes", []):
            lines.append(f"  [{m['index']}] {m['description']}")
    elif decision == "choose_cards":
        lines.append(f"DECISION: {frame.get('title', 'Choose cards')} (source: {frame.get('source')}; pick {frame['min']} to {frame['max']} index/indices):")
        for o in frame.get("options", []):
            text = f" — {o['oracle_text']}" if o.get("oracle_text") else ""
            lines.append(f"  [{o['index']}] {o['name']} {o.get('mana_cost', '')} [{o.get('types', '')}]{text}")
    elif decision == "choose_entity":
        opt_note = " or null to decline" if frame.get("optional") else ""
        lines.append(f"DECISION: {frame.get('title', 'Choose one')} (source: {frame.get('source')}; pick one index{opt_note}):")
        if frame.get("note"):
            lines.append(frame["note"])
        for o in frame.get("options", []):
            if o.get("kind") == "player":
                extra = f" ({o.get('life')} life)"
            elif o.get("kind") == "type":
                extra = ""
            else:
                extra = f" [{o.get('controller')}'s {o.get('zone')}]"
            lines.append(f"  [{o['index']}] {o['name']}{extra}")
    elif decision == "choose_number":
        text = f"\nCard text: {frame['oracle_text']}" if frame.get("oracle_text") else ""
        lines.append(
            f"DECISION: {frame.get('title', 'Choose a number')} (source: {frame.get('source')}; "
            f"integer from {frame['min']} to {frame['max']}): {frame.get('description', '')}{text}"
        )
    elif decision == "confirm":
        note = f"\n{frame['note']}" if frame.get("note") else ""
        lines.append(f"DECISION: Confirm optional effect from {frame.get('source')}: {frame.get('message')}{note}\nReturn confirm=true or confirm=false.")
    else:
        lines.append(f"DECISION: {decision}")

    return "\n".join(lines)


@dataclass
class SeatAgent:
    """One LLM-controlled seat inside a Forge game."""

    seat_index: int
    name: str
    runner: Runner
    system_prompt: str
    decisions_log: Path | None = None
    echo: Callable[[str], None] | None = None
    # Said whatever `echo` is: a limit waited for, or the run's budget gone. A batch of games echoes nothing per decision.
    notify: Callable[[str], None] | None = None
    # On a subscription limit, wait for it to reset and ask again (Forge waits on the reply as long as it takes); without
    # this the limit stops the game. Before, every decision went to Forge's AI: in a 20-game batch on 2026-12-12,
    # Antigravity's quota ran out in game 11, and games 11 to 20 were played more and more by Forge, the last of them wholly.
    wait_for_limit: bool = False
    sleep: Callable[[float], None] = time.sleep
    calls: int = 0
    seconds: float = 0.0
    cost_usd: float = 0.0
    fallbacks: int = 0
    fallback_reasons: Counter[str] = field(default_factory=Counter)
    budget_exhausted: bool = False
    history: list[dict] = field(default_factory=list)

    def decide(self, frame: dict) -> dict:
        """The seat's answer to one of Forge's questions; or `{"fallback_ai": True}` with the reason, for Forge's AI to answer
        it, which is counted and written to the decisions log. A subscription limit is not a fallback: `LimitReached`."""
        try:
            return self._decide(frame)
        except LimitReached:
            raise
        except Exception as exc:  # noqa: BLE001 - a fault of ours on the way to the model: Forge's AI answers, and why is kept
            return self._fallback(frame, f"bridge error: {type(exc).__name__}: {exc}")

    def _decide(self, frame: dict) -> dict:
        if self.budget_exhausted:
            return self._fallback(frame, "budget: the run's limit was reached earlier in the game")
        decision = frame.get("decision", "")
        schema = _SCHEMAS.get(decision)
        if schema is None:
            return self._fallback(frame, f"no schema for the decision {decision!r}")

        prompt = format_decision_prompt(frame)
        while True:
            t0 = time.monotonic()
            try:
                reply = self.runner.ask(self.system_prompt, prompt, schema=schema)
                break
            except BudgetExceeded as exc:
                self.budget_exhausted = True
                self._say(f"  [{self.name}] LLM budget reached; finishing game with Forge AI fallback.")
                return self._fallback(frame, f"budget: {exc}")
            except RunnerError as exc:
                wait = seconds_until_reset(str(exc))
                if wait is None:
                    return self._fallback(frame, f"model error: {exc}")
                if not self.wait_for_limit:
                    raise LimitReached(str(exc), wait) from exc
                self._say(f"  [{self.name}] subscription limit reached; waiting {wait // 60} minutes for it to reset, then asking again.")
                self.sleep(wait)

        dt = round(time.monotonic() - t0, 2)
        self.calls += 1
        self.seconds += reply.seconds or dt
        if reply.cost_usd is not None:
            self.cost_usd += reply.cost_usd
        if not isinstance(reply.data, dict):
            return self._fallback(frame, f"answer not a JSON object: {reply.text[:200]}")
        data = reply.data

        st = frame.get("state") or {}
        record = {
            "seat": self.seat_index,
            "seat_name": self.name,
            "round": st.get("round", 0),
            "turn": st.get("turn", 0),
            "phase": st.get("phase", ""),
            "decision": decision,
            "answer": data,
            "seconds": round(reply.seconds or dt, 2),
            "cost_usd": reply.estimated_cost_usd,
        }
        self.history.append(record)
        if self.decisions_log is not None:
            with self.decisions_log.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        if self.echo:
            why = str(data.get("why", ""))[:90]
            summary = _short_answer(decision, data, frame)
            self.echo(f"  R{st.get('round', 0)} T{st.get('turn', 0)} {st.get('phase', '')} [{self.name}] {decision} -> {summary} ({dt:.1f}s) {why}")
        return data

    def _fallback(self, frame: dict, reason: str) -> dict:
        """Forge's AI answers this one. Counted by reason, and written to the decisions log beside the seat's own answers:
        the reasons were once only echoed to a console, and a quota run out was found in the backend's own log."""
        reason = reason[:500]
        self.fallbacks += 1
        self.fallback_reasons[reason[:160]] += 1
        st = frame.get("state") or {}
        record = {
            "seat": self.seat_index,
            "seat_name": self.name,
            "round": st.get("round", 0),
            "turn": st.get("turn", 0),
            "phase": st.get("phase", ""),
            "decision": frame.get("decision", ""),
            "fallback": reason,
        }
        if self.decisions_log is not None:
            with self.decisions_log.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        if self.echo:
            self.echo(f"  R{record['round']} T{record['turn']} {record['phase']} [{self.name}] {record['decision']} -> Forge AI ({reason[:120]})")
        return {"fallback_ai": True, "reason": reason[:300]}

    def _say(self, line: str) -> None:
        out = self.notify or self.echo
        if out:
            out(line)


def _short_answer(decision: str, data: dict, frame: dict) -> str:
    if decision == "choose_action":
        act = data.get("action", "pass")
        if act == "play" and isinstance(data.get("index"), int):
            opts = frame.get("options") or []
            idx = data["index"]
            if 0 <= idx < len(opts):
                return f"play [{idx}] {opts[idx]['card']}"
        if act == "loop":
            steps = data.get("steps") or []
            rep = data.get("repeat", "?")
            opts = frame.get("options") or []
            names = [opts[i]["card"] for i in steps if isinstance(i, int) and 0 <= i < len(opts)]
            return f"loop x{rep} [{' -> '.join(names) or steps}]"
        return str(act)
    if decision == "mulligan":
        return "KEEP" if data.get("keep") else "MULLIGAN"
    if decision == "declare_attackers":
        return f"attack x{len(data.get('attacks') or [])}"
    if decision == "declare_blockers":
        return f"block x{len(data.get('blocks') or [])}"
    if decision == "choose_number":
        return f"X={data.get('number')}"
    return json.dumps({k: v for k, v in data.items() if k != "why"})
