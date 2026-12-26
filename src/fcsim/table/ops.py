"""The mutations: one small handler each, registered with the arguments it takes.

A batch is a list of mutations applied all at once or not at all. Each mutation is declared once, in `MUTATIONS`:
its name, its arguments with the kind of value each takes, and a sentence for the player. That one table refuses a
stray or misshapen argument before anything is applied, suggests a name for one that does not exist, and writes the
manual players read (`manual()`), so the three cannot drift apart.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from . import ledger, mana, mutations, requests, rules, triggers
from .model import HIDDEN_ZONES, Dice, Game, Obj, TableError
from .told import known


@dataclass
class Told:
    """What a batch produced: a public sentence per op, private sentences by seat, objects the
    caller should be shown, and plain values (rolls, flips) to return. `judged` is what a seat says to the auditor
    and to no other player: a reason, which may speak of its hand (game 5177: a declined trigger's reason, "only
    Call Forth the Tempest, MV 8", was read aloud to the table, and an opponent attacked on it)."""
    public: list[str] = field(default_factory=list)
    private: dict[int, list[str]] = field(default_factory=dict)
    judged: list[str] = field(default_factory=list)
    show: list[int] = field(default_factory=list)
    values: list = field(default_factory=list)

    def secretly(self, seats, sentence: str) -> None:
        for seat in set(seats):
            self.private.setdefault(seat, []).append(sentence)


def seat_number(game: Game, value) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value < len(game.seats):
        raise TableError("bad_seat", f"Seats are numbered 0 to {len(game.seats) - 1}.")
    return value


def amount_of(op: dict, key: str = "count", default: int = 1) -> int:
    value = op.get(key, default)
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 200:
        raise TableError("bad_count", f"{key} must be a whole number from 0 to 200.")
    return value


def _who(game: Game, seat: int) -> str:
    return game.seats[seat].name


def public_name(obj: Obj) -> str:
    return obj.name if obj.public else "a face-down card" if obj.face_down else "a card"


def whereabouts(game: Game, obj: Obj) -> str:
    return "the battlefield" if obj.zone == "battlefield" else "the stack" if obj.zone == "stack" \
        else f"{_who(game, obj.owner)}'s {obj.zone}"


def targets_text(game: Game, targets: list[dict]) -> str:
    """The targets of a spell, an ability or an attack, as the log names them: " targeting Bob, Grizzly Bears (Cat)"."""
    names = []
    for target in targets:
        if "seat" in target:
            names.append(game.seats[target["seat"]].name)
        elif "item" in target:
            names.append(next((i.source_name for i in game.stack if i.id == target["item"]), "a spell"))
        else:
            obj = mutations.get(game, target["obj"])
            names.append(f"{public_name(obj)} ({game.seats[obj.controller].name})")
    return f" targeting {', '.join(names)}" if names else ""


def _selected(game: Game, dice: Dice, actor: int, op: dict) -> list[Obj]:
    """The objects an op names: by handle (`obj`, `objs`) or by place (`from`)."""
    if "from" in op:
        where = op["from"]
        if where.get("seat", actor) != actor and where.get("zone", "library") in HIDDEN_ZONES and not op.get("because"):
            raise TableError("because_required", "Reaching into another player's hidden zone needs a "
                                                 "`because` naming the effect that allows it.")
        return mutations.from_position(game, where, dice, actor)
    ids = op.get("objs") if "objs" in op else [op["obj"]] if "obj" in op else None
    if not ids:
        raise TableError("no_object", f"`{op.get('op')}` needs `obj`, `objs`, or `from` (a position in a hidden zone).")
    return [mutations.get(game, i) for i in ids]


# ---- the registry ----------------------------------------------------------------------------------------------------

def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _number(value) -> bool:
    try:
        return not isinstance(value, bool) and int(value) == float(value)
    except (TypeError, ValueError):
        return False


# The kinds of value an argument takes: (how the manual writes it, whether a value is one). Checked before anything is
# applied; what a kind cannot check here (a handle that has died, a seat out of range) its handler refuses as before.
KINDS: dict[str, tuple[str, Callable[[object], bool]]] = {
    "obj": ("handle", lambda v: _whole(v)),            # handles are resolved to ids before a mutation is read
    "objs": ("[handles]", lambda v: isinstance(v, list)),
    "from": ("a place", lambda v: isinstance(v, dict)),
    "seat": ("seat", _whole),
    "seat?": ("seat | null", lambda v: v is None or _whole(v)),
    "seats": ("[seats]", lambda v: isinstance(v, list) and all(_whole(s) for s in v)),
    "count": ("a whole number", _whole),
    "number": ("a whole number", _number),
    "text": ("\"...\"", lambda v: isinstance(v, (str, int, float)) and not isinstance(v, bool)),
    "flag": ("true | false", lambda v: isinstance(v, (bool, int)) or v is None),
    "map": ("{...}", lambda v: isinstance(v, dict) or v is None),
    "list": ("[...]", lambda v: isinstance(v, list) or v is None),
    "item": ("stack handle", _whole),
    "any": ("", lambda v: True),
}


@dataclass(frozen=True)
class Arg:
    name: str
    kind: str
    required: bool = False
    says: str = ""      # what the manual writes after the name, where the kind's own word is not enough

    def shown(self) -> str:
        return self.name + ("" if self.required else "?") + (f": {self.says}" if self.says else "")


@dataclass(frozen=True)
class Mutation:
    name: str
    args: tuple[Arg, ...]
    run: Callable[[Step], None]
    doc: str = ""
    aliases: tuple[str, ...] = ()
    selects: bool = False   # names objects with obj, objs or from
    own: bool = False       # can be confined to a seat's own cards, permanents, life and mana: what it may do while it answers a question

    @property
    def fields(self) -> tuple[str, ...]:
        return (*(_SELECTED if self.selects else ()), *(a.name for a in self.args))

    def signature(self) -> str:
        """The mutation as the manual writes it; `*` after its name says it names objects, with obj, objs or from."""
        parts = [a.shown() for a in self.args]
        return self.name + ("*" if self.selects else "") + (" {" + ", ".join(parts) + "}" if parts else "")


@dataclass
class Step:
    """One mutation being applied: the game, who applies it, and what to tell."""
    game: Game
    dice: Dice
    actor: int
    op: dict
    told: Told
    by_table: bool = False   # the driver's own repair, or a journal being rebuilt: refusals added for players let it by

    @property
    def me(self) -> str:
        return _who(self.game, self.actor)

    @property
    def because(self) -> str:
        return f" ({self.op['because']})" if self.op.get("because") else ""

    def each(self) -> list[Obj]:
        """The objects a mutation changes: every one it names. `counters`, `attach`, `annotate` and five more took the
        first of several and said nothing of the rest; a journal of then replays so (`rules.every_object_named`)."""
        found = self.objects()
        return found if rules.every_object_named(self.game) else found[:1]

    def objects(self) -> list[Obj]:
        where = self.op.get("from")
        stray = [key for key in where if key not in _PLACE[:None if rules.names_search(self.game) else -1]] if isinstance(where, dict) and not self.by_table else []
        if stray:
            # A key the table did not read was dropped without a word: {"from": {"seat": 2, "zone": "library", "name": "Island"}} took the
            # top card of the library, whatever it was, and Evolving Wilds put Casualties of War onto the battlefield.
            raise TableError("bad_position", f"A place has no {', '.join(f'`{k}`' for k in stray)}: `from` takes {', '.join(_PLACE)}. Nothing was applied.")
        return _selected(self.game, self.dice, self.actor, self.op)

    def seat(self, key: str = "seat", *, mine: bool = False) -> int:
        """The seat an argument names; with `mine`, the actor's own when it is left out."""
        return seat_number(self.game, self.op.get(key, self.actor) if mine else self.op.get(key))

    def say(self, sentence: str) -> None:
        self.told.public.append(sentence)


MUTATIONS: dict[str, Mutation] = {}
ALIASES: dict[str, str] = {}
_SELECTED = ("obj", "objs", "from")
_PLACE = ("seat", "zone", "position", "count", "name")  # `name` last: a place could not name a card before `rules.names_search`


def _arg(spec: str) -> Arg:
    """`name`, `name!` (required), `name=kind`, each optionally followed by `: what the manual says of it`."""
    head, _, says = spec.partition(": ")
    name, _, kind = head.partition("=")
    required = name.endswith("!")
    name = name.rstrip("!")
    kind = kind or _DEFAULT_KIND.get(name, "any")
    assert kind in KINDS, spec
    return Arg(name, kind, required, says)


_DEFAULT_KIND = {"seat": "seat", "count": "count", "controller": "seat", "amount": "count", "delta": "number", "set": "number", "text": "text",
                 "enters": "map", "token": "map", "seats": "seats", "viewers": "seats", "step": "text", "kind": "text", "to": "text",
                 "reason": "text", "prompt": "text", "key": "text", "item": "item", "host": "any", "commander": "obj", "copy_of": "obj"}


def mutation(name: str, *args: str, doc: str = "", aliases: tuple[str, ...] = (), selects: bool = False, own: bool = False):
    def register(run: Callable[[Step], None]) -> Callable[[Step], None]:
        MUTATIONS[name] = Mutation(name, tuple(_arg(a) for a in args), run, doc, aliases, selects, own)
        ALIASES.update({alias: name for alias in aliases})
        return run
    return register


def manual() -> str:
    """Every mutation with its arguments and what it is for, one to a line: the list a player's tool description gives.
    Written from the same table that checks a mutation's arguments, so it is never out of date."""
    lines = ["A mutation is one object in a list applied all at once or not at all: {\"op\": name, ...its arguments, \"because\"?: the "
             "effect}. A mutation marked * names objects: by handle with `obj` (one) or `objs` (several), or by place with `from`: {\"seat\": n, "
             "\"zone\": \"library\", \"position\": \"top\" | \"bottom\", \"count\": k}; {\"seat\": n, \"zone\": \"hand\", \"position\": "
             "\"random\", \"count\": k}; {\"zone\": \"library\", \"name\": NAME, \"count\": k}, cards you search your own library for; {\"seat\": n, "
             "\"zone\": \"graveyard\"}, all of a graveyard. Reaching into another player's hand or library needs a `because` naming the effect. An "
             "argument marked ? may be left out. The mutations:"]
    for m in MUTATIONS.values():
        also = f" (also `{'`, `'.join(m.aliases)}`)" if m.aliases else ""
        lines.append(m.signature() + also + (f" - {m.doc}" if m.doc else ""))
    return "\n".join(lines)


def _check(op: dict) -> None:
    """Refuse an argument the mutation does not read, or one of the wrong kind, before anything is applied. A key
    outside a mutation's fields used to be dropped without a word: in the 72nd game Zuko wrote firebending mana as
    {"mana": {"add": "RRRRR", "expires": "end_combat"}} (annotate's key), the pool took it for this step's mana, and
    five red emptied before blockers were declared."""
    known = MUTATIONS.get(op.get("op"))
    if known is None:
        return  # an unknown mutation is refused when it is applied, with its own message
    stray = [key for key in op if key not in known.fields and key not in ("op", "because")]
    if stray:
        raise TableError("unknown_field", f"`{op['op']}` has no {', '.join(f'`{k}`' for k in stray)}, and the table would have "
                                          f"ignored {'it' if len(stray) == 1 else 'them'}. It takes: "
                                          + (", ".join(known.fields) or "nothing") + ", and `because`. Nothing was applied.")
    for arg in known.args:
        if arg.required and op.get(arg.name) is None:
            raise TableError("bad_arguments", f"`{op['op']}` needs `{arg.name}`. It is written: {known.signature()}. Nothing was applied.")
        if arg.name in op and not KINDS[arg.kind][1](op[arg.name]):
            raise TableError("bad_arguments", f"`{op['op']}.{arg.name}` must be {KINDS[arg.kind][0] or 'given'}"
                                          f"{' (' + arg.says + ')' if arg.says else ''}; you gave {op[arg.name]!r}. Nothing was applied.")


def _unknown(op: dict) -> TableError:
    # The refusal used to point at the tool description, and was met 43 times in twelve games, mostly for a name
    # close to a real one (`add_mana`) or for something another mutation does (`extra_upkeep`).
    kind = op.get("op")
    tried = [str(kind)] if kind else [str(key) for key in op if key != "because"]
    names = sorted(MUTATIONS)
    close = [name for word in tried for name in difflib.get_close_matches(word, names, n=2, cutoff=0.5)
             + [name for name in names if name in word.split("_") and name != word]]
    return TableError("unknown_op", (f"There is no mutation called {kind!r}." if kind else "A mutation names what it does under `op`, and this "
                                     f"one has none: {', '.join(tried) or 'it is empty'}.")
                      + (f" Did you mean {' or '.join(f'`{name}`' for name in dict.fromkeys(close))}?" if close else "")
                      + f" The mutations are: {', '.join(names)}. Nothing was applied.")


def apply_op(game: Game, dice: Dice, actor: int, op: dict, told: Told, *, by_table: bool = False, own: bool = False) -> None:
    """Apply one mutation. `own` is True where the table carries it out by itself (a script, a rule of its own) and
    nobody who has read the cards is saying how much: the replacement effects on the ledger then adjust it, and the
    sentence says so ("mills A, B, C, D, E (1, plus 4 for The Water Crystal)"). A mutation a player writes is taken as written."""
    known = MUTATIONS.get(ALIASES.get(op.get("op"), op.get("op")))
    if known is None:
        raise _unknown(op)
    result = None
    if own and rules.modifiers_apply(game):
        op, result = ledger.adjust(game, op, actor)
    said = len(told.public)
    known.run(Step(game, dice, actor, op, told, by_table))
    if result is not None and result.why and len(told.public) > said:
        told.public[-1] = told.public[-1].rstrip(".") + f" ({result.why})."


def _shaped(op: dict) -> dict:
    """Accept the mutation's name as a key, which agents write again and again, where it has only one
    possible meaning: {"tap": {...}}, {"mill": {}, "seat": 0, "count": 1}, {"move": true, "from": ..., "to": ...}.
    The fourth pod lost 22 calls to it. A key that is also a field of the mutation (a "counters" map
    under `enters`, say) is not at the top level, so nothing is mistaken. A mutation called by another of its
    names is given its own."""
    if "op" in op:
        # {"op": "move", "move": {"obj": ...}, ...}: said twice, and meant once. What is at the top level stands.
        inner = op.get(op["op"]) if isinstance(op["op"], str) else None
        op = {**inner, **{k: v for k, v in op.items() if k != op["op"]}} if isinstance(inner, dict) else op
    else:
        named = [key for key in op if key in MUTATIONS or key in ALIASES]
        if len(named) != 1:
            return op
        inner = op[named[0]] if isinstance(op[named[0]], dict) else {}
        op = {"op": named[0], **inner, **{k: v for k, v in op.items() if k != named[0]}}
    if op.get("op") == "request_choice" and "seat" in op and "seats" not in op:
        op = dict(op)
        op["seats"] = [op.pop("seat")]
    return {**op, "op": ALIASES[op["op"]]} if isinstance(op.get("op"), str) and op["op"] in ALIASES else op


def _beyond_its_own(game: Game, actor: int, op: dict) -> str | None:
    """Why a mutation is more than a seat may make while it answers a question: there it changes only what is its own,
    which is its cards, the permanents it controls, its life, its counters and its mana."""
    known = MUTATIONS.get(op.get("op"))
    if known is None:
        return None  # refused when it is applied, with the mutations there are
    if not known.own:
        return f"`{known.name}` is not something done to one's own cards alone"
    if any(arg.kind in ("seat", "seat?") and op.get(arg.name) not in (None, actor) for arg in known.args) or \
            (isinstance(op.get("from"), dict) and op["from"].get("seat", actor) != actor):
        return f"this `{known.name}` names another player"
    named = [game.objects[i] for i in (op.get("objs") or ([op["obj"]] if "obj" in op else [])) if i in game.objects]
    other = next((obj for obj in named if actor != (obj.controller if obj.zone == "battlefield" else obj.owner)), None)
    return f"{public_name(other)} is not yours" if other is not None else None


def apply_batch(game: Game, dice: Dice, actor: int, batch: list[dict], *, by_table: bool = False, replaying: bool = False, own_only: bool = False) -> Told:
    """`by_table` is True for the driver's own repairs, which are made in the active player's name but are nobody's play.
    `replaying` is True while a journal is rebuilt: what it holds was accepted once, and a refusal added since must let it by.
    `own_only` is True for a seat that is answering a question another player's effect put to it: it may give up what
    is its own (discard its card, sacrifice its permanent, pay its life) before it answers, and nothing else."""
    if not isinstance(batch, list) or not batch or not all(isinstance(op, dict) for op in batch):
        raise TableError("bad_batch", "Give a non-empty list of mutations, each like {\"op\": \"tap\", \"objs\": [...]}.")
    told = Told()
    batch = [_shaped(op) for op in batch]
    for op in batch if not (by_table or replaying) else ():
        _check(op)
    for op in batch if own_only else ():
        if (why := _beyond_its_own(game, actor, op)) is not None:
            raise TableError("not_yours", f"While you answer a question you may change only what is your own (your cards, your permanents, your life, counters and "
                                          f"mana), with {', '.join(name for name, known in MUTATIONS.items() if known.own)}: {why}. Answer the question, and "
                                          "whoever asked carries out the rest. Nothing was applied.")
    for index, op in enumerate(batch):
        if op.get("op") == "request_choice" and index != len(batch) - 1:
            raise TableError("bad_batch", "`request_choice` must be the last mutation in its batch: nothing "
                                          "after it can happen until the answers are in.")
        apply_op(game, dice, actor, op, told, by_table=by_table or replaying)
    return told


# ---- the mutations ---------------------------------------------------------------------------------------------------

@mutation("move", "to!: zone", "position: \"top\" | \"bottom\" (library)", "controller", "enters", "face_down=flag", "reveal=flag", "known_by=list",
          "stay=flag: your own commander only, to leave it there instead of the command zone", selects=True, own=True,
          doc="zones are library, hand, graveyard, exile, command, battlefield. Cards always go to their owner's zones; a token that "
              "leaves the battlefield is gone. The card gets a new handle. A card gets onto the stack by `cast`, never by a move.")
def _move(s: Step) -> None:
    game, op, actor = s.game, s.op, s.actor
    for obj in s.objects():
        if op.get("to") == "stack" and obj.zone != "stack" and rules.cast_not_moved(game) and not s.by_table:
            raise TableError("cast_it", f"{public_name(obj)} gets onto the stack by being cast, not moved: call `cast`, which works during a "
                                        "resolution too (name the effect in `because`; say in the payment's `note` if its mana cost is not "
                                        "paid). A card moved there has no spell to go with it and is in no zone anyone can see.")
        if obj.zone == "graveyard" and op.get("to") == "graveyard" and rules.no_move_to_where_it_is(game):
            # What the table sacrificed or discarded for a cost, done once more by hand with the handle the card had: its player's old
            # handle is followed to the graveyard, and a second "put into a graveyard" would be a fact for a trigger to see.
            s.say(f"{public_name(obj)} is already in {_who(game, obj.owner)}'s graveyard: nothing was moved.")
            continue
        # Who is told the name of a card moved unseen: those who knew it. Its owner knows its own hand, not its library.
        before, origin, knew = public_name(obj), whereabouts(game, obj), ({obj.owner} if obj.zone != "library" else set()) | obj.known_by
        hidden_trip = obj.zone in HIDDEN_ZONES and op.get("to") in HIDDEN_ZONES and not op.get("reveal")
        if op.get("reveal"):
            obj.public = True
            before = obj.name
        name, to = obj.name, op.get("to", "")
        kept_out = bool(op.get("stay")) and actor == obj.owner  # to reanimate it, or to recast it from exile for less
        home = obj.is_commander and to in ("hand", "library") and rules.commander_goes_home(game)
        # Rule 903.9b is its owner's "may". Whoever moves its own commander says which (`stay`); another player's effect chooses nothing
        # for the owner, who is asked. In game 0061 a commander bounced by Cyclonic Rift went to the command zone, and its owner wanted it in hand.
        asked = home and actor != obj.owner and rules.owner_chooses_home(game)
        replaced = home and not kept_out and not asked
        to = "command" if replaced else to
        moved = mutations.move(game, obj, to, position=op.get("position", "top"),
                               controller=op.get("controller"), enters=op.get("enters"),
                               face_down=bool(op.get("face_down")),
                               known_by=op.get("known_by") if not hidden_trip else None if rules.hidden_trip_keeps_knowledge(game)
                               else [actor] if obj.zone == "library" else op.get("known_by"))
        if moved is not None and moved.is_commander and kept_out:
            moved.stays = True
        seen = moved is not None and moved.public
        s.say(f"{s.me} moves {name if seen else before} from {origin} to "
              f"{whereabouts(game, moved) if moved else 'nowhere (a token ceases to exist)'}{s.because}.")
        if replaced:
            s.say(f"{name} is a commander: its owner puts it into the command zone instead of {op.get('to')} (rule 903.9b).")
        if asked and moved is not None and requests.ask_home(game, actor, moved):
            s.say(f"{name} is {_who(game, moved.owner)}'s commander: {_who(game, moved.owner)} may put it into the command zone instead (rule 903.9b), and is asked.")
        if moved is not None and not seen and before != name:
            s.told.secretly((knew | moved.known_by) - {None}, f"That card is {name}.")
        if moved is not None and moved.face_known_to(actor):
            s.told.show.append(moved.id)


def _tap(s: Step) -> None:
    kind, objs = s.op["op"], s.objects()
    for obj in objs:
        if obj.tapped != (kind == "tap"):
            triggers.saw(s.game, "tapped" if kind == "tap" else "untapped", name=obj.name, controller=obj.controller, obj=obj)
        obj.tapped = kind == "tap"
    s.say(f"{s.me} {kind}s {', '.join(public_name(o) for o in objs)}.")


mutation("tap", selects=True, own=True)(_tap)
mutation("untap", selects=True, own=True)(_tap)


@mutation("counters", "seat: a player's counters (poison, rad) in place of an object's", "kind!: \"+1/+1\", \"loyalty\", \"poison\"", "delta", "set",
          selects=True, own=True, doc="give `delta` to add or take away, or `set` for the number there should be.")
def _counters(s: Step) -> None:
    game, op = s.game, s.op
    name = str(op.get("kind", ""))
    if not name:
        raise TableError("bad_counter", "Name the kind of counter, e.g. '+1/+1', 'loyalty', 'poison'.")
    for holder in [game.seats[s.seat()]] if "seat" in op else s.each():
        value = int(op["set"]) if "set" in op else holder.counters.get(name, 0) + int(op.get("delta", 0))
        on_object = isinstance(holder, Obj)
        triggers.saw(game, "counters", name=public_name(holder) if on_object else holder.name, obj=holder if on_object else None,
                     controller=holder.controller if on_object else holder.index, kind=name, delta=value - holder.counters.get(name, 0))
        holder.counters[name] = value
        if value <= 0:
            del holder.counters[name]
        s.say(f"{public_name(holder) if on_object else holder.name} now has {max(value, 0)} {name} counter(s){s.because}.")


@mutation("life", "seat!", "delta", "set", own=True, doc="`delta` for life gained or lost, `set` for a life total that becomes a number.")
def _life(s: Step) -> None:
    player = s.game.seats[s.seat()]
    was = player.life
    player.life = int(s.op["set"]) if "set" in s.op else player.life + int(s.op.get("delta", 0))
    if player.life != was:
        triggers.saw(s.game, "life", name=player.name, controller=player.index, delta=player.life - was)
    s.say(f"{player.name} is at {player.life} life{s.because}.")


@mutation("create_token", "token: {name, types, power, toughness, text}", "count", "controller", "enters", "copy_of: handle of what it copies")
def _create_token(s: Step) -> None:
    game, op = s.game, s.op
    controller = s.seat("controller", mine=True)
    definition = dict(op.get("token") or {})
    if "copy_of" in op:
        source = mutations.get(game, op["copy_of"])
        definition = {"name": source.name, "copy": True, **definition}
        if rules.tapped_entry(game):
            lookup = getattr(game, "_lookup", None)
            source_tapped = bool(known(source, lookup).get("enters_tapped"))
            printed = (lookup(definition["name"]) if lookup else None) or {}
            if source_tapped != bool(printed.get("enters_tapped")):
                definition["enters_tapped"] = source_tapped
    if not definition.get("name"):
        raise TableError("bad_token", "Give the token a definition: {name, types, power, toughness, text}.")
    made = [mutations.create_token(game, controller, definition, enters=op.get("enters")) for _ in range(amount_of(op))]
    s.told.show += [obj.id for obj in made]
    s.say(f"{s.me} creates {len(made)} {definition['name']} token(s) for {_who(game, controller)}.")


@mutation("attach", "host: handle | null", selects=True)
def _attach(s: Step) -> None:
    host = mutations.get(s.game, s.op["host"]) if s.op.get("host") is not None else None
    for obj in s.each():
        obj.attached_to = host.id if host else None
        s.say(f"{s.me} attaches {public_name(obj)} to {public_name(host)}." if host else f"{s.me} unattaches {public_name(obj)}.")


@mutation("mana", "add=text: \"RRG\"", "remove=text", "until=text: " + " | ".join(f'"{t}"' for t in mana.LIFETIMES), "keep=text", "colors=text", "seat", own=True,
          doc="mana made and not spent at once (firebending, a ritual, a mana ability activated by itself) goes into your mana pool, which "
              "everyone sees; a payment spends it with `pool`. It empties as the step ends unless `until` says an effect keeps it "
              "(\"kept\": while a permanent of yours says unspent mana is not lost). `remove` takes mana out. `keep` with `colors` makes "
              "what is in your pool last: \"until end of turn, you don't lose unspent red mana\" is {keep: \"end_of_turn\", colors: \"R\"}.")
def _mana(s: Step) -> None:
    # Floating mana had nowhere to live: it was a note on a permanent, and the auditor twice caught it spent twice.
    op = s.op
    player = s.game.seats[s.seat(mine=True)]
    added, removed = mana.parse_mana(op.get("add", "")) if op.get("add") else [], mana.parse_mana(op.get("remove", "")) if op.get("remove") else []
    until, keep = str(op.get("until") or "step"), op.get("keep")
    if added is None or removed is None or not (added or removed or keep) or until not in mana.LIFETIMES or (keep and keep not in mana.LIFETIMES):
        raise TableError("bad_mana", "Give `add` (or `remove`) as mana, such as \"RRG\" or \"{R}{R}{G}\", and `until` as one of: "
                                     + ", ".join(mana.LIFETIMES) + " (the default, step, empties as this step ends); or `keep` alone, "
                                     "with one of those, for what is already in the pool.")
    mana.spend(s.game, player.index, removed)
    if keep:
        # A spell that says "until end of turn, you don't lose unspent red mana" (The Last Agni Kai) is no permanent the
        # table could see keeping it; its player says so, and what is in the pool lasts at least that long.
        colors = set(str(op.get("colors") or "WUBRGC"))
        for floating in player.pool:
            if floating[0] in colors and mana.outlasts(keep, floating[1]):
                floating[1] = keep
    player.pool += [[color, until] for color in added]
    holds = "".join(f"{{{m[0]}}}" for m in player.pool) or "nothing"
    said = (f"adds {''.join('{' + c + '}' for c in added)}" + ("" if until == "step" else f" (until {until.replace('_', ' ')})") if added
            else f"removes {''.join('{' + c + '}' for c in removed)}" if removed else f"keeps the mana in their pool (until {str(keep).replace('_', ' ')})")
    s.say(f"{player.name} {said}{s.because}; their mana pool holds {holds}.")


_DELAY_STEPS = ("upkeep", "draw", "main1", "begin_combat", "end_combat", "main2", "end")


@mutation("delay", "step!: " + " | ".join(_DELAY_STEPS), "text!", "whose=any: \"mine\" | seat", "source=obj: the card it is about",
          doc="a delayed trigger (\"return it at the beginning of the next end step\"): the table puts it in front of you when that "
              "step next begins, on anyone's turn unless `whose` says otherwise. Without `source` it is about what you are resolving.")
def _delay(s: Step) -> None:
    # A delayed triggered ability belongs to no permanent ("return it at the beginning of the next end
    # step", after the card that said so has left), so no hook can carry it. In the fifth pod Norin the
    # Wary's return was forgotten on three turns out of three.
    op, actor = s.op, s.actor
    step, text = str(op.get("step", "")), str(op.get("text", "")).strip()
    if step not in _DELAY_STEPS or not text:
        raise TableError("bad_delay", "A delayed trigger needs `text` and a `step`: upkeep, draw, main1, begin_combat, end_combat, main2 or end.")
    whose = actor if op.get("whose") == "mine" else seat_number(s.game, op["whose"]) if isinstance(op.get("whose"), int) else "any"
    # The card it is about, as a script's "self": Nine-Lives Familiar's "return it at the beginning of the next end step" was
    # delayed with no card to its name, and the script its player wrote for it when the step came moved nothing.
    resolving = s.game.resolution["item"] if s.game.resolution else None
    about = mutations.get(s.game, op["source"]) if op.get("source") is not None else \
        next((o for o in s.game.objects.values() if resolving is not None and o.id in (resolving.source, resolving.obj)), None)
    card = about.uid if about is not None else (resolving.bound.get("self") if resolving is not None else None)
    s.game.ledger.append(ledger.delayed(step=step, whose=whose, controller=actor, text=text,
                                        bound={"self": card} if card is not None and rules.delayed_knows_its_card(s.game) else None))
    s.say(f"{s.me} will have a trigger at the beginning of the next {step} step"
          + ("" if whose == "any" else f" of {_who(s.game, whose)}'s turn") + f": {text}")


@mutation("annotate", "text", "seat", 'expires=any: "eot" | {"next_turn": seat}', selects=True, own=True,
          doc="put a note on an object, or a timed effect on its affected player using seat (e.g. The One Ring's protection).")
def _annotate(s: Step) -> None:
    text, expires = str(s.op.get("text", "")), s.op.get("expires")
    duration = f" (until {expires})" if expires else ""
    if rules.timed_effects(s.game):
        if isinstance(expires, dict) and expires.keys() == {"next_turn"}:
            until = seat_number(s.game, expires["next_turn"])
            duration = f" (until {_who(s.game, until)}'s next turn)"
        elif expires not in (None, "eot"):
            raise TableError("bad_duration", 'Use expires "eot" or {"next_turn": seat}.')
        elif expires is None and not s.by_table:
            seats = "|".join(re.escape(seat.name) for seat in s.game.seats)
            if re.search(rf"\buntil (?:your|their|(?:{seats})['’]s) next turn\b", text, re.I):
                raise TableError("bad_duration", 'Give {"expires": {"next_turn": seat}} for that duration. For a player effect name the affected seat instead of an object.')
        if "seat" in s.op:
            if not expires or any(key in s.op for key in _SELECTED) or not text.strip():
                raise TableError("bad_arguments", "A player effect needs seat, text and expires, with no object selected.")
            seat = s.seat()
            s.game.ledger.append({"kind": "static", "source": None, "controller": seat, "text": text, "expires": expires})
            s.say(f"{_who(s.game, seat)}: {text}{duration}.")
            return
    for obj in s.each():
        obj.annotations.append({"text": text, "expires": expires})
        s.say(f"{public_name(obj)}: {text}{duration}.")


@mutation("clear_annotations", "seat", selects=True)
def _clear_annotations(s: Step) -> None:
    if rules.timed_effects(s.game) and "seat" in s.op:
        if any(key in s.op for key in _SELECTED):
            raise TableError("bad_arguments", "Choose a seat or objects to clear.")
        seat = s.seat()
        ledger.clear_player_effects(s.game, seat)
        s.say(f"{s.me} clears the effects noted on {_who(s.game, seat)}.")
        return
    for obj in s.each():
        obj.annotations = []
        s.say(f"{s.me} clears the notes on {public_name(obj)}.")


@mutation("set_controller", "controller!", selects=True)
def _set_controller(s: Step) -> None:
    for obj in s.each():
        mutations.control(s.game, obj, s.seat("controller"))
        obj.entered_turn = s.game.turn.number  # it has not been under this control since the turn began
        s.say(f"{_who(s.game, obj.controller)} now controls {public_name(obj)}{s.because}.")


@mutation("face", "face_down=flag", "transformed=flag", selects=True)
def _face(s: Step) -> None:
    for obj in s.each():
        if "face_down" in s.op:
            obj.face_down = bool(s.op["face_down"])
            obj.public = not obj.face_down
            obj.known_by = set() if obj.public else {obj.controller}
        if "transformed" in s.op:
            obj.transformed = bool(s.op["transformed"])
        s.say(f"{s.me} turns {obj.name if obj.public else 'a permanent'} "
              f"{'face down' if obj.face_down else 'to its other face' if obj.transformed else 'face up'}.")


@mutation("phase", "out=flag", selects=True)
def _phase(s: Step) -> None:
    for obj in s.each():
        obj.phased_out = bool(s.op.get("out", True))
        s.say(f"{public_name(obj)} phases {'out' if obj.phased_out else 'in'}.")


@mutation("damage", "amount", selects=True, doc="damage marked on a permanent.")
def _damage(s: Step) -> None:
    for obj in s.each():
        obj.damage += amount_of(s.op, "amount")
        triggers.saw(s.game, "damage", name="A source", controller=None, to="permanent", target_id=obj.id, amount=amount_of(s.op, "amount"), combat=False)
        s.say(f"{public_name(obj)} has {obj.damage} damage marked on it{s.because}.")


@mutation("draw", "seat", "count", own=True)
def _draw(s: Step) -> None:
    seat = s.seat(mine=True)
    drawn = mutations.draw(s.game, seat, amount_of(s.op))
    s.say(f"{_who(s.game, seat)} draws {len(drawn)} card(s){s.because}." + (" Their library is empty." if s.game.seats[seat].drew_from_empty else ""))
    s.told.show += [o.id for o in drawn if seat == s.actor]


@mutation("mill", "seat", "count", own=True)
def _mill(s: Step) -> None:
    seat = s.seat(mine=True)
    milled = [mutations.move(s.game, s.game.objects[i], "graveyard") for i in list(s.game.seats[seat].library[:amount_of(s.op)])]
    s.say(f"{_who(s.game, seat)} mills {', '.join(o.name for o in milled) or 'nothing'}{s.because}.")


@mutation("shuffle", "seat", own=True)
def _shuffle(s: Step) -> None:
    seat = s.seat(mine=True)
    mutations.shuffle(s.game, seat, s.dice)
    s.say(f"{_who(s.game, seat)}'s library is shuffled.")


def _look(s: Step) -> None:
    game, op, actor, kind = s.game, s.op, s.actor, s.op["op"]
    if "from" not in op and "obj" not in op and "objs" not in op:  # a whole hand
        objs = [game.objects[i] for i in game.seats[s.seat()].hand]
        if op.get("seat") != actor and not op.get("because"):
            raise TableError("because_required", "Looking at another player's hand needs a `because`.")
    else:
        objs = s.objects()
    viewers = range(len(game.seats)) if kind == "reveal" else [seat_number(game, v) for v in op.get("viewers", [actor])]
    place = whereabouts(game, objs[0]) if objs else "an empty zone"
    for obj in objs:
        obj.public = obj.public or kind == "reveal"
        obj.known_by |= set(viewers) if not obj.public else set()
    names = ", ".join(o.name for o in objs) or "nothing"
    if kind == "reveal":
        s.say(f"{s.me} reveals {names} from {place}{s.because}.")
    else:
        s.say(f"{', '.join(_who(game, v) for v in viewers)} look(s) at {len(objs)} card(s) in {place}{s.because}.")
        s.told.secretly(viewers, f"The card(s) in {place}: {names}.")
    s.told.show += [o.id for o in objs if o.face_known_to(actor)]


mutation("look", "seat: a whole hand", "viewers", selects=True, own=True, doc="the viewers, by default you, learn the cards.")(_look)
mutation("reveal", "seat: a whole hand", "viewers", selects=True, own=True, doc="everyone learns the cards.")(_look)


@mutation("discard_random", "seat", "count", own=True)
def _discard_random(s: Step) -> None:
    seat = s.seat(mine=True)
    picked = mutations.from_position(s.game, {"seat": seat, "zone": "hand", "position": "random", "count": amount_of(s.op)}, s.dice, seat)
    gone = [mutations.move(s.game, obj, "graveyard") for obj in picked]
    s.say(f"{_who(s.game, seat)} discards {', '.join(o.name for o in gone) or 'nothing'} at random{s.because}.")


@mutation("roll", "sides=count", "count")
def _roll(s: Step) -> None:
    sides = amount_of(s.op, "sides", 6)
    rolls = [s.dice.pick(max(sides, 1)) + 1 for _ in range(amount_of(s.op))]
    s.told.values.append({"roll": rolls, "sides": sides})
    s.say(f"{s.me} rolls d{sides}: {', '.join(map(str, rolls))}{s.because}.")


@mutation("flip_coin", "count")
def _flip_coin(s: Step) -> None:
    flips = ["heads" if s.dice.pick(2) else "tails" for _ in range(amount_of(s.op))]
    s.told.values.append({"flip": flips})
    s.say(f"{s.me} flips: {', '.join(flips)}{s.because}.")


@mutation("designate", "key!: \"monarch\" and the like", "seat=seat?")
def _designate(s: Step) -> None:
    holder = None if s.op.get("seat") is None else s.seat()
    s.game.designations[str(s.op.get("key", ""))] = holder
    s.say(f"{s.op.get('key')}: {_who(s.game, holder) if holder is not None else 'nobody'}.")


@mutation("commander_damage", "seat!", "commander!", "amount", "set=count",
          doc="only for damage the table did not count itself, or with `set` to correct a wrong total.")
def _commander_damage(s: Step) -> None:
    player, source = s.game.seats[s.seat()], mutations.get(s.game, s.op["commander"])
    key = f"{source.name} ({_who(s.game, source.owner)})"
    player.commander_damage[key] = amount_of(s.op, "set") if "set" in s.op else player.commander_damage.get(key, 0) + amount_of(s.op, "amount")
    s.say(f"{player.name} has taken {player.commander_damage[key]} commander damage from {key}.")


@mutation("eliminate", "seat!", "reason", doc="only where a card says a player loses or leaves: one who has lost by the rules is removed by the table.")
def _eliminate(s: Step) -> None:
    seat = s.seat()
    loser = s.game.seats[seat]
    if not s.by_table and s.game.gated and rules.losers_not_removed_by_players(s.game) and (
            loser.life <= 0 or loser.counters.get("poison", 0) >= 10 or loser.drew_from_empty or any(n >= 21 for n in loser.commander_damage.values())):
        # Nothing brings a player back, so the driver has the turn so far audited before it removes one. In a whole game
        # it never got the chance: each player at 0 life was removed by hand, in the same wake as the damage.
        raise TableError("table_does_it", f"{loser.name} has lost by a state-based action, which the table sees for itself: it removes them "
                                          "as soon as anyone would get priority, once the turn so far has been checked. Leave this out "
                                          "and finish what you are doing.")
    mutations.eliminate(s.game, seat, reason=str(s.op["reason"]) if s.op.get("reason") else None)
    s.say(f"{_who(s.game, seat)} is out of the game: {s.op.get('reason', 'no reason given')}.")


@mutation("extra_turn", "seat")
def _extra_turn(s: Step) -> None:
    s.game.turn.extra_turns.append(s.seat(mine=True))
    s.say(f"{_who(s.game, s.game.turn.extra_turns[-1])} will take an extra turn{s.because}.")


@mutation("extra_combat")
def _extra_combat(s: Step) -> None:
    mutations.insert_combat(s.game)
    s.say(f"There will be an additional combat phase{s.because}.")


@mutation("extra_step", "step!: upkeep | draw | main1 | main2 | end", "count", "seat", doc="this turn, which must be the turn it is.")
def _extra_step(s: Step) -> None:
    # "You get an additional upkeep step after this phase" (Obeka, Splitter of Seconds); "there is an additional end
    # step". Players reached for extra_step and extra_upkeep 30 times in twelve games before there was one.
    game = s.game
    if s.op.get("seat", game.turn.active) != game.turn.active:
        raise TableError("bad_step", f"A step is part of the turn it is in, and this is {_who(game, game.turn.active)}'s turn: leave "
                                     "`seat` out. For a whole turn of another player's, use extra_turn.")
    for _ in range(amount_of(s.op)):
        mutations.insert_step(game, str(s.op.get("step", "")))
    s.say(f"There will be {amount_of(s.op)} additional {s.op.get('step')} step(s) this turn{s.because}.")


@mutation("end_turn")
def _end_turn(s: Step) -> None:
    mutations.end_turn(s.game)
    s.say(f"{s.me} ends the turn{s.because}.")


@mutation("skip_step", "step!")
def _skip_step(s: Step) -> None:
    mutations.skip_step(s.game, s.op.get("step", ""))
    s.say(f"The {s.op.get('step')} step will be skipped{s.because}.")


_COUNTERED_TO = ("graveyard", "exile", "hand", "library", "command")


@mutation("counter", "item!: stack handle", "to: " + " | ".join(_COUNTERED_TO), "position: \"top\" | \"bottom\" (library)", aliases=("remove_from_stack",),
          doc="takes a spell or ability off the stack, countered or not. A spell's card goes to its owner's graveyard, or where `to` "
              "says; a copy or a token ceases to exist; an ability just goes.")
def _counter(s: Step) -> None:
    game, op = s.game, s.op
    item = next((i for i in game.stack if i.id == op.get("item")), None)
    if item is None:
        raise TableError("gone", "That stack item is no longer on the stack.")
    card = game.objects.get(item.obj) if item.obj is not None else None
    if card is None or card.zone != "stack" or not rules.countered_card_has_a_zone(game):
        game.stack.remove(item)
        s.say(f"{s.me} removes an ability from the stack{s.because}." if not rules.countered_card_has_a_zone(game) else
              f"{s.me} counters {item.source_name} ({_who(game, item.controller)}){s.because}: it leaves the stack.")
        return
    # Unwind countered Delayed Blast Fireball with remove_from_stack, the stack item went, and the card was in no zone.
    to = str(op.get("to") or "graveyard")
    if to not in _COUNTERED_TO:
        raise TableError("bad_zone", f"A countered spell's card goes to one of: {', '.join(_COUNTERED_TO)} (its owner's graveyard if you say nothing).")
    name, owner = public_name(card), _who(game, card.owner)
    if card.token is not None:
        mutations.cease(game, card)
        s.say(f"{s.me} counters {name} ({_who(game, item.controller)}){s.because}: a token, it ceases to exist.")
        return
    asked = card.is_commander and to in ("hand", "library") and s.actor != card.owner and rules.owner_chooses_home(game)
    home = card.is_commander and to in ("hand", "library") and not asked  # rule 903.9b; from a graveyard or exile it goes home when priority is next given
    moved = mutations.move(game, card, "command" if home else to, position=op.get("position", "top"))
    s.say(f"{s.me} counters {name} ({_who(game, item.controller)}){s.because}: it goes to {owner}'s {moved.zone}"
          + (" zone, as a commander may instead of " + to if home else "") + ".")
    if asked and requests.ask_home(game, s.actor, moved):
        s.say(f"{name} is {owner}'s commander: {owner} may put it into the command zone instead (rule 903.9b), and is asked.")


@mutation("copy", "item!: stack handle", "targets=list: new ones, as for cast", "controller",
          doc="a copy of a spell or ability, on the stack above it with its targets, modes and X. It is not cast, and you resolve it.")
def _copy(s: Step) -> None:
    # Rule 707.10. An unknown `copy` was tried in one game, and its player then resolved the original twice by hand.
    game, op = s.game, s.op
    item = next((i for i in game.stack if i.id == op.get("item")), None)
    if item is None:
        raise TableError("gone", "That stack item is no longer on the stack: only what is on the stack can be copied.")
    controller = s.seat("controller", mine=True)
    copy = replace(item, id=game.new_id(), controller=controller, obj=None, payment="", auto_permanent=False, bound=dict(item.bound),
                               targets=[dict(target) for target in (op["targets"] if op.get("targets") is not None else item.targets)],
                               modes=list(item.modes), script=list(item.script) if item.script else None)
    copy.bound.pop("trigger_cause", None)  # the copy was put there by this effect, independently of the reported event
    game.stack.append(copy)
    game.turn.passed = []  # something new is on the stack: everyone gets priority again
    triggers.aimed(game, copy)
    s.say(f"{s.me} copies {item.source_name} ({_who(game, item.controller)}){s.because}: the copy is on the stack"
          + (f" under {_who(game, controller)}'s control" if controller != s.actor else "") + f"{targets_text(game, copy.targets)}.")


@mutation("request_choice", "seats!", "prompt!", "options=list", "mana_cost",
          doc="pause for each seat to act, e.g. search its library and shuffle with its answer. With mana_cost (e.g. {2}{U}), pay spends that mana. Must be last.")
def _request_choice(s: Step) -> None:
    request = requests.ask(s.game, s.actor, [seat_number(s.game, v) for v in s.op.get("seats", [])], str(s.op.get("prompt", "")), s.op.get("options"), mana_cost=s.op.get("mana_cost"))
    s.say(f"{s.me} asks {', '.join(_who(s.game, v) for v in request['waiting'])}: {request['prompt']}")
