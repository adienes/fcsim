"""Who answers for a seat: anything with `decide(frame) -> answer`.

`SeatAgent` asks a model, `RandomPilot` picks at random (no model calls; it doubles as a fuzzer for the bridge).
"""

from __future__ import annotations

import random
import time
from collections import Counter, deque
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from pathlib import Path

from ...agents import Halt, LimitReached, Reply, Runner, RunnerError, UnusableReply, seconds_until_reset
from ...files import add_line, read_lines
from .frames import DECISIONS, PLAN_MAX_CHARS, answer_schema, check_answer, choice_bounds, chosen_labels, is_number_frame
from .prompt import card_texts, format_decision_prompt


@dataclass(kw_only=True)
class Pilot:
    """Answers one seat's decisions and keeps the record: every answer, with the labels of what it chose, and every
    decision handed to Forge's AI instead, with why."""

    seat_index: int
    name: str
    decisions_log: Path | None = None
    echo: Callable[[str], None] | None = None
    # Said whatever `echo` is: a limit waited for, or the run's budget gone. A batch of games echoes nothing per decision.
    notify: Callable[[str], None] | None = None
    calls: int = 0
    seconds: float = 0.0
    cost_usd: float = 0.0
    unpriced_calls: int = 0  # calls with no price: `cost_usd` leaves them out, so it is a floor, not an estimate
    fallbacks: int = 0
    fallback_reasons: Counter[str] = field(default_factory=Counter)
    history: list[dict] = field(default_factory=list)

    def decide(self, frame: dict) -> dict:
        """The seat's answer to one of Forge's questions; or `{"fallback_ai": True}` with the reason, for Forge's AI to answer
        it, which is counted and written to the decisions log. A limit reached, or an API that refuses every request, is not
        a fallback: `Halt` stops the game."""
        try:
            return self._decide(frame)
        except Halt:
            raise
        except Exception as exc:  # noqa: BLE001 - a fault of ours on the way to an answer: Forge's AI answers, and why is kept
            return self._fallback(frame, f"bridge error: {type(exc).__name__}: {exc}")

    def _decide(self, frame: dict) -> dict:
        raise NotImplementedError

    def close(self) -> None:
        """The game is over: what the pilot held for it (a model's conversation) ends."""

    def _record(self, frame: dict, data: dict, seconds: float, cost_usd: float | None) -> dict:
        st = frame.get("state") or {}
        record = {
            "seat": self.seat_index,
            "seat_name": self.name,
            "round": st.get("round", 0),
            "turn": st.get("turn", 0),
            "phase": st.get("phase", ""),
            "decision": frame.get("decision", ""),
            "source": frame.get("source", ""),
            "title": frame.get("title", ""),
            **({"number": data.get("number")} if is_number_frame(frame) else {"choices": data.get("choices"), **({"name": data["name"]} if data.get("name") else {})}),
            "labels": chosen_labels(frame, data),
            "why": str(data.get("why", "")),
            **({"plan": str(data["plan"])} if data.get("plan") else {}),
            "seconds": round(seconds, 2),
            "cost_usd": cost_usd,
            # What was on offer, so a declined option can be read back with its facts (a free cast's mana value limit);
            # card text is left out, the state has it.
            **({"range": [frame["number_min"], frame["number_max"]]} if is_number_frame(frame) else
               {"options": [{k: v for k, v in o.items() if k != "text"} for o in frame.get("options") or []]}),
            **({"groups": frame["groups"]} if frame.get("groups") else {}),
        }
        self.seconds += seconds
        self.history.append(record)
        if self.decisions_log is not None:
            add_line(self.decisions_log, record)
        if self.echo:
            shown = "; ".join(record["labels"])[:120]
            self.echo(f"  R{record['round']} T{record['turn']} {record['phase']} [{self.name}] {record['decision']} -> "
                      f"{shown} ({seconds:.1f}s) {record['why'][:90]}")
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
            add_line(self.decisions_log, record)
        if self.echo:
            self.echo(f"  R{record['round']} T{record['turn']} {record['phase']} [{self.name}] {record['decision']} -> Forge AI ({reason[:120]})")
        return {"fallback_ai": True, "reason": reason[:300]}

    def _say(self, line: str) -> None:
        out = self.notify or self.echo
        if out:
            out(line)


BROKE_THE_RULES = "answer broke the frame's rules twice"  # why a seat's question went to Forge's AI, where that was the model's doing


def telemetry(pilots: Collection[Pilot]) -> dict:
    """What a game's pilots were asked and what it cost, in all and by seat. A cost is None, not a low figure, where any
    call had no price."""

    def of(pilot: Pilot) -> dict:
        runner = getattr(pilot, "runner", None)
        return {"model": getattr(runner, "model", None), "effort": getattr(runner, "effort", None), "calls": pilot.calls,
                "seconds": round(pilot.seconds, 2), "estimated_cost_usd": None if pilot.unpriced_calls else round(pilot.cost_usd, 4),
                "unpriced_calls": pilot.unpriced_calls, "fallbacks": pilot.fallbacks,
                "fallback_reasons": dict(pilot.fallback_reasons.most_common())}

    return {"calls": sum(p.calls for p in pilots), "seconds": round(sum(p.seconds for p in pilots), 2),
            "estimated_cost_usd": None if any(p.unpriced_calls for p in pilots) else round(sum(p.cost_usd for p in pilots), 4),
            "fallbacks": sum(p.fallbacks for p in pilots), "by_seat": {p.name: of(p) for p in pilots}}


class RecordMismatch(Halt):
    """A game broken off cannot go on from its record: Forge asks another question than it asked then (the bridge, Forge or
    the deck has changed since)."""


def _option_keys(question: dict) -> list[tuple[int, str, int]]:
    """What tells each option apart whatever its index: its group, its label, and which of those alike it is."""
    seen: Counter[tuple[int, str]] = Counter()
    keys = []
    for option in question.get("options") or []:
        said = (option.get("group", -1), option["label"])
        keys.append((*said, seen[said]))
        seen[said] += 1
    return keys


def recorded_answers(decisions: Path) -> dict[str, deque[dict]]:
    """Each seat's answers in a game's decisions log, in order."""
    answers: dict[str, deque[dict]] = {}
    for record in read_lines(decisions):
        answers.setdefault(record["seat_name"], deque()).append(record)
    return answers


@dataclass(kw_only=True)
class SeatAgent(Pilot):
    """One LLM-piloted seat: asks its runner, checks the answer against the frame, and asks once more if it broke a rule."""

    runner: Runner
    system_prompt: str
    # On a subscription limit, wait for it to reset and ask again (Forge waits on the reply as long as it takes); without
    # this the limit stops the game. Before, every decision went to Forge's AI: in a 20-game batch on 2026-12-12,
    # Antigravity's quota ran out in game 11, and games 11 to 20 were played more and more by Forge, the last of them wholly.
    wait_for_limit: bool = False
    sleep: Callable[[float], None] = time.sleep
    # The cards whose text this conversation has been shown: a runner that keeps a conversation (stream-json, up to
    # --session-turns decisions) has it in context; one that starts a new one for each ask is shown it every time.
    described: set[str] = field(default_factory=set)
    # The seat's latest plan, {"text", "round"}: shown with each decision, so a plan outlives the conversation it was made in
    # (until 2026-12-20 the conversation was the only memory, restarted every --session-turns decisions or never kept).
    plan: dict = field(default_factory=dict)
    # The seat's answers in this same game when it was broken off (`recorded_answers`): given again, at no cost, before the
    # runner is asked anything. The game is dealt from its seed, so it comes to where it stopped, and goes on from there.
    recorded: deque[dict] = field(default_factory=deque)
    logged: bool = False  # `recorded` is in `decisions_log` already, and is not written there again

    def close(self) -> None:
        close = getattr(self.runner, "close", None)
        if callable(close):
            close()

    def keep_plan(self, said: object, round_: int) -> None:
        if isinstance(said, str) and said.strip():
            self.plan = {"text": said.strip()[:PLAN_MAX_CHARS], "round": round_}

    def _repeat(self, frame: dict, past: dict) -> dict:
        """The recorded answer, if this is the question it answered; its options may come in another order (Forge keeps some
        in sets). It counts in the seat's calls and cost: they are the whole game's, where the run's budget counts only what
        is asked now."""
        now, then = _option_keys(frame), _option_keys(past)
        if frame.get("decision") != past["decision"] or ("fallback" not in past and (
                frame.get("title", "") != past["title"] or sorted(now) != sorted(then))):
            raise RecordMismatch(f"{self.name} was asked {past['decision']} {past.get('title', '')!r} in round {past['round']}, "
                                 f"and is now asked {frame.get('decision')} {frame.get('title', '')!r}")
        if "fallback" in past:
            return self._fallback(frame, past["fallback"])
        self.calls += 1
        self.cost_usd += past["cost_usd"] or 0.0
        self.unpriced_calls += past["cost_usd"] is None
        self.keep_plan(past.get("plan"), past["round"])
        data = {k: past[k] for k in ("number", "choices", "name", "why", "plan") if k in past}
        if now != then:
            data["choices"] = [now.index(then[i]) for i in data["choices"]]
        return self._record(frame, data, past["seconds"], past["cost_usd"])

    def _decide(self, frame: dict) -> dict:
        if self.recorded:
            log, self.decisions_log = self.decisions_log, None if self.logged else self.decisions_log
            try:
                return self._repeat(frame, self.recorded.popleft())
            finally:
                self.decisions_log = log
        decision = frame.get("decision", "")
        if decision not in DECISIONS:
            return self._fallback(frame, f"no such decision {decision!r}")
        if not is_number_frame(frame) and not frame.get("options"):
            return self._fallback(frame, f"no options in the {decision!r} frame")

        schema = answer_schema(frame)
        starts = getattr(self.runner, "starts_session", None)
        if starts is None or starts(self.system_prompt):
            self.described.clear()
        texts = {n: t for n, t in card_texts(frame.get("state") or {}).items() if n not in self.described}
        self.described.update(texts)
        prompt = format_decision_prompt(frame, texts, self.plan)
        spent, cost, err = 0.0, 0.0, None  # `cost` is None as soon as one of the replies has no price
        for _ in range(2):
            t0 = time.monotonic()
            reply, err = self._ask(prompt, schema)
            if reply is None:
                return self._fallback(frame, err)
            spent += reply.seconds or round(time.monotonic() - t0, 2)
            self.calls += 1
            if reply.cost_usd is None:
                self.unpriced_calls += 1
                cost = None
            else:
                self.cost_usd += reply.cost_usd
                cost = None if cost is None else round(cost + reply.cost_usd, 6)
            err = err or check_answer(frame, reply.data)
            if err is None:
                self.keep_plan(reply.data.get("plan"), (frame.get("state") or {}).get("round", 0))
                return self._record(frame, reply.data, spent, cost)
            prompt = f"{prompt}\n\nYour answer {reply.text[:300]} broke a rule: {err}. Answer again."
        return self._fallback(frame, f"{BROKE_THE_RULES}: {err}")

    def _ask(self, prompt: str, schema: dict) -> tuple[Reply | None, str | None]:
        """The runner's reply and what is wrong with it, if anything, waiting out a subscription limit if told to; or no
        reply and why there is none. A billed reply without a usable answer comes back with its fault, to be asked again
        and counted like any other call."""
        while True:
            try:
                return self.runner.ask(self.system_prompt, prompt, schema=schema), None
            except UnusableReply as exc:
                return exc.reply, str(exc)
            except Halt:
                # A spent budget once came here and handed the rest of the game to Forge's AI, and a shared budget the rest
                # of the run: Forge against Forge, recorded as the pilots' games.
                raise
            except RunnerError as exc:
                wait = seconds_until_reset(str(exc))
                if wait is None:
                    return None, f"model error: {exc}"
                if not self.wait_for_limit:
                    raise LimitReached(str(exc), wait) from exc
                self._say(f"  [{self.name}] subscription limit reached; waiting {wait // 60} minutes for it to reset, then asking again.")
                self.sleep(wait)


@dataclass(kw_only=True)
class RandomPilot(Pilot):
    """Chooses uniformly at random among the legal options, seeded: no model calls. A baseline, and a fuzzer for the bridge:
    every option it can reach is one the bridge must be able to carry out."""

    seed: int | str = 0
    rng: random.Random = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self.rng = random.Random(self.seed)

    def answer(self, frame: dict) -> dict:
        if is_number_frame(frame):
            return {"number": self.rng.randint(frame["number_min"], frame["number_max"]), "why": "random"}
        options = [o for o in frame.get("options") or [] if not o.get("write")]  # no name of its own to write
        if frame.get("groups"):
            by_group: dict[int, list[int]] = {}
            for o in options:
                by_group.setdefault(o["group"], []).append(o["index"])
            return {"choices": [self.rng.choice(by_group[g["group"]]) for g in frame["groups"]], "why": "random"}
        lo, hi = choice_bounds(frame)
        k = self.rng.randint(lo, hi)
        if frame.get("repeats") and any("copies" in o for o in options):
            pool = [o["index"] for o in options for _ in range(o.get("copies", 1))]
            choices = self.rng.sample(pool, min(k, len(pool)))
        elif frame.get("repeats"):
            choices = [self.rng.choice(options)["index"] for _ in range(k)]
        else:
            choices = self.rng.sample([o["index"] for o in options], min(k, len(options)))
            left = [o for o in options if o["index"] not in choices]
            while left and sum(o.get("worth", 0) for o in options if o["index"] in choices) < frame.get("least", 0):
                choices.append(left.pop(self.rng.randrange(len(left)))["index"])  # more to crew with, until it is enough
        return {"choices": choices, "why": "random"}

    def _decide(self, frame: dict) -> dict:
        if not is_number_frame(frame) and not frame.get("options"):
            return self._fallback(frame, f"no options in the {frame.get('decision', '')!r} frame")
        data = self.answer(frame)
        if err := check_answer(frame, data):
            return self._fallback(frame, f"random answer broke the frame's rules: {err}")
        self.calls += 1
        return self._record(frame, data, 0.0, 0.0)
