"""The ledger: what the card-blind table has been told about the permanents in play, and how it reads it.

An entry is a plain dict, as it is in the journal and in every view, typed here as `Entry` and built only by the
constructors below. The kinds:

- hold: a mechanical step the table must not perform by itself.
- step_trigger, event_trigger, delayed: abilities that trigger (see `triggers` for an event trigger's pattern).
- static: a continuous effect, as text for the players.
- replacement: an effect that changes something as it happens, as data: a pattern over the event that would
  happen, in the vocabulary of `triggers`, and an adjustment to its amount. The table applies it wherever it
  performs that event itself: {"on": {"event": "milled", "who": "opponent"}, "adjust": {"plus": 4}}.

Two questions are asked of the ledger whenever the table is about to do something by itself, and both are answered
here from data. `adjusted`: what do the replacement effects written as data make of it? `bearing`: does any entry
that is *not* written as data speak of this kind of event? If one does, the table cannot know what it changes, and
hands the step to a player instead of acting (`unsure`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TypedDict

from . import rules, triggers
from .model import Game, Obj, TableError


class Entry(TypedDict, total=False):
    kind: str                  # one of KINDS, or "delayed"
    text: str
    source: int | None         # the permanent it belongs to; None for a delayed trigger
    controller: int
    on: dict                   # event_trigger, replacement: a pattern over facts
    adjust: dict               # replacement: one of ADJUSTMENTS -> a number, or {"instead": "nothing"}
    missed: bool               # event_trigger with text alone that the table has failed to offer
    script: list
    scripted: bool             # the script has earned its trust: the table resolves the trigger itself
    step: str                  # hold, step_trigger, delayed
    seat: int                  # hold: whose step
    whose: int | str           # step_trigger: "each" or a seat; delayed: "any" or a seat
    bound: dict                # delayed: what "self" and "it" meant when it was made
    expires: str | dict


KINDS = ("hold", "step_trigger", "event_trigger", "static", "replacement")  # what a hook may be
ADJUSTMENTS = ("plus", "times", "set")


def _pattern(on, *, exceptions: bool = True) -> dict:
    """A hook's `on` as the ledger keeps it: plain values, and with `exceptions` the narrower pattern under `except`."""
    kept = {k: v for k, v in on.items() if isinstance(v, (str, int, bool, list))}
    if exceptions and isinstance(on.get("except"), dict) and (excepted := _pattern(on["except"], exceptions=False)):
        kept["except"] = excepted
    return kept


def adjustment_problem(on, adjust) -> str | None:
    """Why this is not a replacement the table can apply, or None if it is one."""
    if not isinstance(on, dict) or not isinstance(adjust, dict) or len(adjust) != 1:
        return "it needs `on`, a pattern, and `adjust` with exactly one of plus, times, set or instead"
    (how, value), = adjust.items()
    if how == "instead":
        return None if value == "nothing" else "`instead` can only be \"nothing\""
    if how not in ADJUSTMENTS or not isinstance(value, int) or isinstance(value, bool) or value < 0:
        return f"`adjust` is one of {', '.join(ADJUSTMENTS)} with a whole number, or {{\"instead\": \"nothing\"}}"
    if not any(_fits_kind(on, concern) for concern in CONCERNS.values() if concern.would):
        return "its pattern is about nothing the table does by itself: " + ", ".join(k for k, c in CONCERNS.items() if c.would)
    return None


def from_hook(hook: dict, source: Obj, *, script_problem, shaped, exceptions: bool = True) -> Entry:
    """An auditor's hook as a ledger entry. Validation happens here, at the boundary: what gets past is well formed.
    `exceptions` is False only to replay a journal from before a pattern could carry one (`rules.patterns_know_when`)."""
    if hook.get("kind") not in KINDS or source is None:
        raise TableError("bad_hook", f"A hook needs a kind ({', '.join(KINDS)}) and a source on the battlefield: {hook!r}")
    kind = hook["kind"]
    entry: Entry = {"kind": kind, "text": str(hook.get("text", "")), "source": source.id, "controller": hook.get("controller", source.controller)}
    if kind == "event_trigger" and isinstance(hook.get("on"), dict):
        entry["on"] = _pattern(hook["on"], exceptions=exceptions)  # a pattern over facts: see `triggers`
    if kind == "event_trigger" and "on" not in entry and hook.get("missed"):
        entry["missed"] = True  # text alone, and the table has failed to offer it: whoever describes the card next is asked for a pattern
    script = shaped(hook.get("script"))
    if script and kind in ("event_trigger", "step_trigger") and script_problem(script) is None:
        # `scripted` is the driver's word that this script has earned its trust; without it the script is only kept.
        entry["script"], entry["scripted"] = script, bool(hook.get("scripted"))
    if kind == "hold":
        entry["step"], entry["seat"] = hook.get("step"), hook.get("seat", source.controller)
    elif kind == "step_trigger":
        entry["step"], entry["whose"] = hook.get("step"), hook.get("whose", "each")
    elif kind == "replacement" and adjustment_problem(hook.get("on"), hook.get("adjust")) is None:
        # One the table cannot apply is kept as its text, and the table then leaves what it speaks of to the players.
        entry["on"], entry["adjust"] = _pattern(hook["on"], exceptions=exceptions), dict(hook["adjust"])
    return entry


def delayed(*, step: str, whose: int | str, controller: int, text: str, script: list | None = None, bound: dict | None = None) -> Entry:
    """A delayed trigger: it belongs to no permanent, and is used up by the step it waits for."""
    entry: Entry = {"kind": "delayed", "step": step, "whose": whose, "controller": controller, "text": text, "source": None}
    if script is not None:
        entry["script"] = script
    if script is not None or bound is not None:
        entry["bound"] = dict(bound or {})
    return entry


def same(a: Entry, b: Entry) -> bool:
    """Whether two entries say the same thing of the same permanent, whatever words they use."""
    return {k: v for k, v in a.items() if k != "text"} == {k: v for k, v in b.items() if k != "text"}


def hold(game: Game, step: str, seat: int) -> Entry | None:
    return next((e for e in game.ledger if e.get("kind") == "hold" and e.get("step") == step and e.get("seat") == seat), None)


def of_kind(game: Game, kind: str) -> list[Entry]:
    return [e for e in game.ledger if e.get("kind") == kind]


def forget(game: Game, sources) -> None:
    """Drop everything written for these permanents."""
    game.ledger[:] = [e for e in game.ledger if e.get("source") not in sources]


def clear_player_effects(game: Game, seat: int) -> None:
    """Remove the temporary effects recorded directly on this player."""
    game.ledger[:] = [e for e in game.ledger if not (e.get("kind") == "static" and e.get("source") is None and "expires" in e and e.get("controller") == seat)]


def forget_gone(game: Game) -> None:
    """A hook lasts as long as its permanent."""
    game.ledger[:] = [e for e in game.ledger if e.get("source") is None or e["source"] in game.objects]


# ---- what an entry bears on ------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Concern:
    """A kind of event the table performs by itself, and how a ledger entry's text is known to speak of it.

    `words` is what such text says. With `marked`, the text must also read as something that changes an event (a
    "would", an "instead", a "can't"), so that "creatures with +1/+1 counters have trample" does not bear on counters.
    `would` is the pattern of the fact the event records, where replacement effects written as data can adjust it."""
    words: str
    marked: bool = True
    would: dict | None = None

    def spoken_of(self, text: str) -> bool:
        if not self.marked:
            return bool(re.search(self.words, text, re.I))
        # The words and the mark in one sentence: "{T}, Pay 2 life: Draw a card. This creature can't be blocked." changes no
        # draw. And a "can't" or a "don't" must be about the words: "creatures with +1/+1 counters can't be blocked" changes no counter.
        forbidden = re.compile(_FORBIDS + "(?:" + self.words + ")", re.I)
        return any(re.search(self.words, sentence, re.I) and (_MARKED.search(sentence) or forbidden.search(sentence))
                   for sentence in re.split(r"(?<=[.!?])\s+|\n", text))


_MARKED = re.compile(r"\binstead\b|\bwould\b|\btwice\b|\bdoubled?\b|\bprevent|\bthat (?:many|much)\b", re.I)   # it replaces or changes an amount
_FORBIDS = r"(?:\bcan(?:'|’)t|\bcannot|\bdo(?:es)?n(?:'|’)t|\bskips?|\bno more than)\W+(?:\w+\W+){0,3}?"            # or forbids, a few words before
CONCERNS: dict[str, Concern] = {
    "draw": Concern(r"\bdr(?:aws?|awn|ew)\b", would={"event": "moved", "from": "library", "to": "hand"}),
    "mill": Concern(r"\bmill(?:s|ed)?\b|\bwould\b[^.]*\bgraveyards?\b", would={"event": "moved", "from": "library", "to": "graveyard"}),
    "life": Concern(r"\blife\b", would={"event": "life"}),
    "counters": Concern(r"\bcounters?\b", would={"event": "counters"}),
    "token": Concern(r"\btokens?\b", would={"event": "moved", "to": "battlefield", "token": True}),
    "damage": Concern(r"\bdamage\b", would={"event": "damage"}),
    "untap": Concern(r"\buntaps?\b"),
    "loss": Concern(r"\b(?:lose|win)s? the game\b"),
    # The three the table already asked, each in its own words before there was one place to ask. They are kept word for
    # word: a journal replays by them. None needs the mark of a replacement: "indestructible" changes a death by itself.
    "combat": Concern(r"damage|prevent|protection|can't be blocked|assign", marked=False),
    "death": Concern(r"indestructible|prevent|regenerat|can't be destroyed|umbra armor|totem armor|damage can't|instead", marked=False),
    "unspent_mana": Concern(r"unspent", marked=False),
    # Where a sacrificed permanent goes, asked since `rules.deaths_read_closely` (before, by "death"): no indestructibility or
    # regeneration stops a sacrifice (rule 701.21a), so only an effect that would send it elsewhere bears on it.
    "sacrifice": Concern(r"\bdie[sd]?\b|\bdestroyed\b|\bgraveyards?\b|\bleaves? the battlefield\b"),
}
# "death" as it is read since `rules.deaths_read_closely`: the same words, but an "instead" only in a sentence of dying, a
# graveyard or damage. Game 8954, event 1569: Pavel Chekov's "If you would draw a card, you may instead ..." kept the table
# from moving a sacrificed fetch land, and would have kept it from burying any creature with lethal damage.
_GOES = r"\bdie[sd]?\b|\bdestroyed\b|\bgraveyards?\b|\bleaves? the battlefield\b|\bdamage\b"
_DEATH_CLOSELY = Concern(r"indestructible|prevent|regenerat|can't be destroyed|umbra armor|totem armor|damage can't|"
                         rf"(?:{_GOES})[^.\n]*\binstead\b|\binstead\b[^.\n]*(?:{_GOES})", marked=False)


def _fits_kind(on: dict, concern: Concern) -> bool:
    """Whether a pattern is about the kind of event this concern is."""
    want, would = triggers.pattern(on), concern.would or {}
    return bool(would) and want.get("event") == would["event"] and all(want.get(key) in (None, value) for key, value in would.items() if key != "token")


def expressed(entry: Entry) -> bool:
    """Whether the table can apply this entry itself: a replacement written as data."""
    return entry.get("kind") == "replacement" and "on" in entry and "adjust" in entry


def bears_on(entry: Entry, kind: str, *, closely: bool = False) -> bool:
    """Whether this entry, which the table cannot apply itself, speaks of events of this kind. Only a continuous or a
    replacement effect can: a trigger changes nothing as it happens. `closely` reads "death" as
    `rules.deaths_read_closely` has it."""
    if entry.get("kind") not in ("static", "replacement") or expressed(entry):
        return False
    concern = _DEATH_CLOSELY if closely and kind == "death" else CONCERNS[kind]
    return concern.spoken_of(str(entry.get("text", "")))


def bearing(game: Game, kind: str, *, controller: int | None = None, present: bool = True) -> list[Entry]:
    """The entries on the ledger that bear on events of this kind (one of CONCERNS) and are not data the table can
    apply: while there is one, the table does not perform such an event by itself. With `controller`, only that
    player's permanents count. `present` is False only to replay a journal from when an entry counted for the rest
    of the call in which its permanent left."""
    closely = rules.deaths_read_closely(game)
    return [e for e in game.ledger if bears_on(e, kind, closely=closely) and (controller is None or e.get("controller") == controller)
            and (not present or (e.get("source") is None and "expires" in e)
                 or (e.get("source") in game.objects and game.objects[e["source"]].zone == "battlefield"))]


def named(game: Game, entry: Entry) -> str:
    source = game.objects.get(entry.get("source"))
    return source.name if source is not None and source.public else "an effect"


def said(game: Game, entry: Entry) -> str:
    """An entry as the reason the table gives for leaving something to a player."""
    return f"{named(game, entry)} says \"{entry.get('text', '')}\""


def reason(game: Game, kind: str, *, controller: int | None = None) -> str | None:
    """Why the table does not perform an event of this kind by itself, or None if nothing on the ledger bears on it."""
    return "; ".join(said(game, e) for e in bearing(game, kind, controller=controller)) or None


def sacrifice_reason(game: Game) -> str | None:
    """Why the table does not move a permanent sacrificed for a cost by itself, or None."""
    return reason(game, "sacrifice" if rules.deaths_read_closely(game) else "death")


# ---- replacement effects written as data -----------------------------------------------------------------------------

@dataclass(frozen=True)
class Adjusted:
    amount: int
    why: str = ""              # "1, plus 4 for The Water Crystal": empty when nothing changed it
    unsure: str | None = None  # why the table cannot say what the amount becomes


def would(game: Game, concern: str, /, *, seat: int | None, amount: int | None, obj: Obj | None = None, **more) -> dict:
    """The fact an event of this kind would record if the table performed it now: what a replacement's pattern is
    matched against. `seat` is who it happens to (who draws, mills, gains or loses), or who controls what does it."""
    template = CONCERNS[concern].would or {}
    name = game.seats[seat].name if seat is not None else "something"
    if concern == "draw" and seat is not None and rules.patterns_know_when(game):
        more.setdefault("nth", game.turn.draws.get(seat, 0) + 1)  # which card of the step it would be, as the draw itself will record
    fact = triggers.fact(game, template["event"], name=name, controller=seat, obj=obj, **{k: v for k, v in template.items() if k != "event"}, **more)
    return {**fact, "kind_of": concern, "amount": amount}


def _matching(game: Game, fact: dict) -> list[Entry]:
    found = []
    for entry in game.ledger:
        if not expressed(entry) or entry.get("source") not in game.objects:
            continue
        on = entry["on"] if fact.get("amount") is not None else {k: v for k, v in entry["on"].items() if k != "min"}
        if on.get("token") and not fact.get("token"):
            continue
        if triggers.matches(on, fact, entry, exceptions=rules.patterns_know_when(game), nowhere=rules.created_from_nowhere(game)):
            found.append(entry)
    return found


def _order_matters(entries: list[Entry]) -> bool:
    """Several replacement effects apply in the order the affected player chooses (rule 616.1). The table chooses
    nothing: it applies them only where every order gives the same result."""
    hows = {next(iter(e["adjust"])) for e in entries}
    return len(entries) > 1 and hows not in ({"plus"}, {"times"})


def adjusted(game: Game, fact: dict) -> Adjusted:
    """What the replacement effects on the ledger make of an event the table is about to perform, from `would`."""
    amount = fact.get("amount")  # None: not known yet, and the question is only whether the table could say
    if amount is not None and amount <= 0:
        return Adjusted(amount)  # nothing would happen, so nothing is replaced ("one or more")
    why_not = [said(game, e) for e in bearing(game, fact["kind_of"])]
    entries = _matching(game, fact)
    if not why_not and _order_matters(entries):
        why_not = [" and ".join(named(game, e) for e in entries) + " both change it, and the order is the affected player's to choose"]
    if why_not or amount is None:
        return Adjusted(amount or 0, unsure="; ".join(why_not) or None)
    parts = [str(amount)]
    for entry in entries:
        (how, value), = entry["adjust"].items()
        if how == "instead":
            return Adjusted(0, f"nothing instead of {amount}, for {named(game, entry)}")
        amount = amount + value if how == "plus" else amount * value if how == "times" else value
        parts.append(f"{how} {value} for {named(game, entry)}" if how != "set" else f"which becomes {value} for {named(game, entry)}")
    return Adjusted(amount, ", ".join(parts) if entries else "")


# The mutations that are events of a kind the ledger may change, each with the argument that holds its amount.
_AMOUNT_OF = {"draw": ("draw", "count"), "mill": ("mill", "count"), "life": ("life", "delta"), "counters": ("counters", "delta"),
              "create_token": ("token", "count"), "damage": ("damage", "amount")}


def would_do(game: Game, op: dict, actor: int) -> dict | None:
    """The fact a concrete mutation would record, if it is an event the ledger may change; None for any other, and for
    one that sets a number outright. `amount` None in the mutation means the table does not know it yet."""
    if op.get("op") not in _AMOUNT_OF or "set" in op:
        return None
    kind, key = _AMOUNT_OF[op["op"]]
    amount = op.get(key, 1 if key == "count" else 0)
    if kind in ("draw", "mill"):
        return would(game, kind, seat=op.get("seat", actor), amount=amount)
    if kind == "life":
        return would(game, kind, seat=op["seat"], amount=None if amount is None else abs(amount), delta=amount if amount is not None else -1)
    if kind == "counters":
        obj = game.objects.get(op.get("obj")) if "seat" not in op else None
        seat = op["seat"] if "seat" in op else obj.controller if obj is not None else None
        return would(game, kind, seat=seat, obj=obj, amount=None if amount is None else abs(amount), kind=str(op.get("kind", "")),
                     delta=amount if amount is not None else -1)
    if kind == "token":
        definition = op.get("token") or {}
        fact = would(game, kind, seat=op.get("controller", actor), amount=amount)
        return {**fact, "token": True, "type_line": " ".join(str(definition.get(k, "")) for k in ("types", "type_line", "subtypes")).strip()}
    target = game.objects.get(op.get("obj"))
    return would(game, kind, seat=None, amount=amount, to="permanent", target_id=target.id if target else None, combat=False)


def adjust(game: Game, op: dict, actor: int) -> tuple[dict, Adjusted | None]:
    """A mutation the table is about to apply by itself, as the replacement effects on the ledger make it."""
    fact = would_do(game, op, actor)
    if fact is None:
        return op, None
    result = adjusted(game, fact)
    if result.unsure or not result.why:
        return op, result
    key = _AMOUNT_OF[op["op"]][1]
    return {**op, key: result.amount * (-1 if op.get(key, 0) < 0 else 1)}, result


def unsure(game: Game, ops: list[dict], actor: int) -> str | None:
    """Why the table cannot carry these mutations out by itself, or None if it can: an effect it cannot apply speaks
    of what one of them does."""
    for op in ops:
        fact = would_do(game, op, actor)
        reason = adjusted(game, fact).unsure if fact is not None else None
        if reason:
            return reason
    return None
