"""The hook library: what auditors have written for each card, kept across games, and what may be read from it.

A hook is one line of what a card-blind table needs to know about a permanent: a step it must not perform by itself, a
trigger at a step, a trigger on something happening (with a pattern over what the table can see), a continuous effect,
a replacement effect (with, where it only changes an amount, the pattern and the adjustment the table applies itself).
The auditor writes them; the library keeps them by card, relative to the permanent's controller, so that another copy of
the card, or the same card coming back, has its hooks from the moment it arrives and not from the audit a turn later.
In the second pod Wilhelt died, was recast, and missed his end-step trigger.

Everything here is model-free: which entry a permanent reads, whether a card's entry is complete, whether a script has
earned the table's trust, and whether the auditor has anything left to write for a permanent at all.
"""

from __future__ import annotations

import difflib
import json
import re
import secrets
from pathlib import Path

from ..cards import CardDatabase
from ..table import ledger, mechanics, scripts, triggers


class HookLibrary:
    """The hooks known for each card and token: read from a JSON file if there is one, taught by a game's own ledger,
    and written back as audits describe more. `known` maps a library key (see `library_key`) to that card's hooks."""

    def __init__(self, path: str | Path | None, database: CardDatabase) -> None:
        self.path, self.database = (Path(path) if path else None), database
        saved = json.loads(self.path.read_text(encoding="utf-8")) if self.path and self.path.is_file() else {}
        self.known = self._reusable(saved)

    def _reusable(self, entries: dict[str, list[dict]]) -> dict[str, list[dict]]:
        """Exclude grants we can rule out from the printed faces, and every entry for a card that enters as a copy. The
        original object keeps its full ledger."""
        kept = {}
        for name, hooks in entries.items():
            card = self.database.find(name) if not name.startswith("token:") else None
            if card is not None and enters_as_a_copy(card):
                continue
            if card and hooks:
                lines = [line.strip() for face in card.faces for line in re.sub(r"\([^)]*\)", "", face.oracle_text).splitlines() if line.strip()]
                if all(re.fullmatch(r"\{T\}: Add [^.]*\.", line) for line in lines):
                    hooks = []
                elif all(_hookless(face.oracle_text, (), face.name) and
                         not re.search(r'\b(?:when|whenever|at|gains?|has|have)\b|"', face.oracle_text, re.I) for face in card.faces):
                    # Entry conditions and activated abilities can coexist with a grant. Preserve their own entry hooks.
                    hooks = [h for h in hooks if h.get("kind") not in ("event_trigger", "step_trigger")]
            kept[name] = hooks
        return kept

    def learn_ledger(self, game) -> set[int]:
        """Take up what a game's ledger already holds, where the library knows nothing better: a resumed game has a
        ledger to learn from. Returns the permanents it describes, which need no hooks from the library again."""
        hooked, from_ledger = set(), {}
        for entry in game.ledger:
            source = game.objects.get(entry.get("source"))
            if source is not None:
                hooked.add(source.id)
                from_ledger.setdefault(library_key(source), []).append(relative(entry, source.controller))
        self.known = {name: _tidy([own_trigger(name, hook) for hook in hooks]) for name, hooks in self._reusable({**from_ledger, **self.known}).items()}
        return hooked

    def remember(self, hooks: dict[str, list[dict]]) -> None:
        """Write these cards' hooks into the library. Other games may be writing too: merge into what is on disk now, and swap the file in whole."""
        self.known.update(self._reusable(hooks))
        if not self.path or not hooks:
            return
        on_disk = json.loads(self.path.read_text(encoding="utf-8")) if self.path.is_file() else {}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        scratch = self.path.with_suffix(f".{secrets.token_hex(4)}.tmp")
        scratch.write_text(json.dumps(self._reusable({**on_disk, **hooks}), indent=1, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        scratch.replace(self.path)

    def of(self, obj) -> list[dict] | None:
        """The library's hooks for this permanent, as kept (relative to its controller), or None if it has none. A token
        reads only what was written for a token made exactly as it was, never a card's entry or another token's."""
        return self.known.get(library_key(obj))

    def ready(self, obj) -> list[dict] | None:
        """The library's hooks made ready for this permanent (see `absolute`), or None if the library has none for it."""
        kept = self.of(obj)
        return None if kept is None else absolute(kept, obj, self.database)

    def lacks(self, obj) -> str | None:
        """What this permanent's entry lacks, if its card has more triggered abilities or replacement effects than the entry has."""
        card = printed(obj, self.database) if not obj.face_down else None
        return _incomplete(card, self.known[obj.name]) if card is not None and obj.name in self.known else None

    def described(self, card) -> bool:
        """Whether a permanent of this card arrives with nothing owed: the library holds an entry for it with as many
        triggers and replacement effects as its text has, or its text has nothing a hook could say. A card that is never
        a permanent owes none."""
        if not _a_permanent(card) or enters_as_a_copy(card):
            return True  # a copy is described in its own game, as what it copied
        if card.name in self.known:
            return _incomplete(card, self.known[card.name]) is None
        return trigger_abilities(card) == 0 and _hookless(card.front.oracle_text, card.keywords, card.name)

    def undescribed(self, cards) -> list[str]:
        """Of these cards, the permanents whose hooks are still to be written, by name: in a game each waits for the
        first audit after it arrives, and whatever it triggers on before then is nobody's to offer."""
        return sorted({card.name for card in cards if not self.described(card)})

    def owes_nothing(self, obj, ledger: list[dict]) -> bool:
        """Whether the auditor has nothing to write down for this permanent as it stands: its text has nothing a hook
        could say, or it took all its hooks from the library as it arrived."""
        described = any(e.get("source") == obj.id and e.get("kind") != "delayed" for e in ledger)
        if obj.token is not None:
            return described or _hookless(str(obj.token.get("text") or ""), mechanics.KEYWORDS)
        card = self.database.find(obj.name)
        if card is None:
            return False
        if enters_as_a_copy(card):
            return described
        if obj.name not in self.known:
            return needs_nothing_written(card, self.known) or (trigger_abilities(card) == 0 and _hookless(card.front.oracle_text, card.keywords, card.name))
        return needs_nothing_written(card, self.known) or (described and _incomplete(card, self.known[obj.name]) is None)


def _a_permanent(card) -> bool:
    return not {"Instant", "Sorcery"} & set(card.table_facts().get("types") or [])


# A permanent whose abilities are settled as it enters, by a copy or by a choice. What an audit writes for one describes that
# game's copy or choice, and is no description of the card: kept in the library, Sakashima the Impostor and Spark Double were
# Archon of Cruelty in every later game, and Herald's Horn and Urza's Incubator favoured Dragons and Slivers in decks of Wizards.
def enters_as_a_copy(card) -> bool:
    """Whether this card's permanent may enter as a copy of something: it is whatever it copied, and nothing the library could hold."""
    return bool(re.search(r"\benters? as a copy\b", card.front.oracle_text, re.I))


def chooses_as_it_enters(card) -> bool:
    """Whether this card's permanent makes a choice as it enters ("As Herald's Horn enters, choose a creature type"): what
    is written for it outside a game says "the chosen type"; what an audit writes may say which, and is not kept."""
    itself = "|".join(re.escape(n) for n in {card.name, card.front.name, card.front.name.split(",")[0]})
    return bool(re.search(rf"\bAs (?:this \w+|{itself}) enters, choose\b", card.front.oracle_text, re.I))


def describe_cards(names: list[str], auditor, library: HookLibrary, *, batch: int = 8, echo=lambda line: None) -> dict:
    """Have the auditor write hooks for cards outside a game, several cards to a call, and keep them in the library: a
    deck described once before its first game has its triggers offered from the first time each card arrives. Only the
    cards the library does not yet describe are asked about. A script written here has been seen once, and earns the
    table's trust at an audit in a game, as any other does. Returns what was asked and written."""
    cards = {name: card for name in dict.fromkeys(names) if (card := library.database.find(name)) is not None}
    todo = [card for card in cards.values() if not library.described(card)]
    written, incomplete = {}, []
    for start in range(0, len(todo), batch):
        group = todo[start:start + batch]
        echo(f"describing {', '.join(card.name for card in group)} ...")
        found, _ = auditor.describe([card.name for card in group])
        fresh = {}
        for card in group:
            if card.name not in found:
                continue  # left out of the answer: it stays undescribed, and an audit writes it when it arrives
            hooks = []
            for hook in found[card.name]:
                if hook.get("kind") not in ledger.KINDS or not hook.get("text"):
                    continue
                hook = {k: v for k, v in hook.items() if k not in ("scripted", "script_seen", "script_revoked") and v is not None}
                if "script" in hook:
                    hook["script"] = scripts.shaped(hook["script"])
                    if scripts.problem(hook["script"]) is None:
                        hook |= {"script_seen": 1, "script_revoked": False}
                    else:
                        del hook["script"]
                hooks.append(own_trigger(card.name, hook))
            fresh[card.name] = _tidy(hooks)
            if _incomplete(card, fresh[card.name]) is not None:
                incomplete.append(card.name)
        library.remember(fresh)
        written |= fresh
    return {"asked": [card.name for card in todo], "written": sorted(written), "incomplete": incomplete,
            "already": len(cards) - len(todo), "unknown": [name for name in dict.fromkeys(names) if name not in cards]}


TOKEN = "token:"  # how a token's entry in the hook library begins; no card's name does


def library_key(obj) -> str:
    """The name a permanent's hooks are kept under. A card's is its name. A token's is everything it was made with, so
    that what an auditor wrote for one Zombie token with decayed is never read by a plain 2/2 Zombie, or by a card that
    shares the name: three such entries in the library gave every later Soldier firebending."""
    if obj.token is None:
        return obj.name
    made = {k: obj.token.get(k) for k in ("name", "types", "power", "toughness", "text", "copy") if obj.token.get(k) not in (None, "", False)}
    return TOKEN + " ".join(json.dumps(made, sort_keys=True, ensure_ascii=False).lower().split())


def printed(obj, database: CardDatabase):
    """The card a permanent is, for what is printed on it; None for a token, whatever card shares its name."""
    return database.find(obj.name) if getattr(obj, "token", None) is None else None


def hook_key(hook: dict) -> tuple | None:
    """What makes two hooks the same ability: their kind and what they fire on, not their wording. A replacement is also
    what it does to the amount; one the table cannot apply, like a continuous effect, is only its words."""
    on, kind = hook.get("on") or {}, hook.get("kind")
    if not on and kind == "event_trigger":
        return None
    key = (kind, hook.get("step"), str(hook.get("whose", hook.get("seat"))),
           *(str(triggers.pattern(on).get(k)) for k in ("event", "from", "to", "who", "self", "attached", "other", "kind", "sign")), len(on.get("any_of") or []))
    if kind == "replacement":
        return (*key, json.dumps(hook.get("adjust"), sort_keys=True), None if ledger.expressed(hook) else hook.get("text"))
    return (*key, hook.get("text")) if kind == "static" else key


def _tidy(hooks: list[dict]) -> list[dict]:
    """One hook for one ability. Descriptions of the same card written at different times differ in
    wording and in detail; of those that would fire on the same thing, the first stands. A hook that is
    text alone is dropped when a patterned one says much the same."""
    kept: list[dict] = []
    for hook in hooks:
        key = hook_key(hook)
        if key is None or not any(key == k for k, _ in kept):
            kept.append((key, hook))
    patterned = [h for k, h in kept if k is not None and h.get("kind") == "event_trigger"]
    return [h for k, h in kept if k is not None or not any(
        difflib.SequenceMatcher(None, str(h.get("text", "")).lower(), str(p.get("text", "")).lower()).ratio() > 0.5 for p in patterned)]


def own_trigger(name: str, hook: dict) -> dict:
    """A backstop for a hook whose text plainly says it triggers on its own permanent ("Whenever The
    Wise Mothman enters or attacks", "When this land enters") but whose `on` does not: without
    `self` the table would offer it whenever anything entered or attacked."""
    if hook.get("kind") != "event_trigger":
        return hook
    if re.search(r"\bwhen(?:ever)? (?:equipped|enchanted|fortified) (?:creature|land|permanent|artifact)\b", str(hook.get("text", "")), re.I):
        # The same for what it is attached to: written as "anyone's creature attacks", Pip-Boy 3000 asked
        # its controller about every attack at the table while it lay unattached.
        on = {k: v for k, v in (hook.get("on") or {}).items() if k != "who"}
        return {**hook, "on": {**on, "attached": True}} if on.get("event") or on.get("any_of") else hook
    short = re.escape(name.split(",")[0])
    found = re.search(rf"\bwhen(?:ever)? (?:this \w+|{re.escape(name)}|{short}) (enters|attacks|dies|leaves)", str(hook.get("text", "")), re.I)
    if not found:
        return hook
    on = dict(hook.get("on") or {})
    on.setdefault("event", found[1].lower())
    on.setdefault("who", "you")
    return {**hook, "on": {**on, "self": True}}


def relative(entry: dict, controller: int) -> dict:
    """A ledger entry as a hook that can be written again for another copy of the card: whoever
    controlled the permanent is remembered as "its controller", not as a seat number."""
    hook = {k: v for k, v in entry.items() if k != "source"}
    return {k: ("its controller" if k in ("controller", "seat", "whose") and v == controller else v) for k, v in hook.items()}


_CHOICES = re.compile(r"\b(may|targets?|chooses?|up to|unless|if|random|any number|instead|x|that many|for each|equal to|where|or|each time|twice)\b", re.I)


def script_trusted(card, hook: dict) -> bool:
    """Whether the table may carry this hook's script out by itself. All of: the script uses only the
    table's own operations; the auditor has written the same script for this card at two audits or more;
    no finding has ever been made against it; and the card's printed ability, found from the hook's
    text, has no choice, target, condition or variable amount in its effect."""
    if card is None or not hook.get("script") or scripts.problem(hook["script"]) or hook.get("script_revoked") or hook.get("script_seen", 0) < 2:
        return False
    lines = [re.sub(r"\([^)]*\)", "", line).strip() for face in card.faces for line in face.oracle_text.splitlines()]
    scored = [(difflib.SequenceMatcher(None, str(hook.get("text", "")).lower(), line.lower()).ratio(), line) for line in lines if line]
    ratio, printed = max(scored, default=(0, ""))
    effect = printed.split(", ", 1)[1] if ", " in printed else printed
    if any(step.get(k) in scripts.AMOUNTS for step in hook["script"] if isinstance(step, dict) for k in ("count", "delta")):
        effect = re.sub(r"\bthat (many|much)\b", "", effect, flags=re.I)  # a variable amount the table saw for itself is no unknown
    return ratio >= 0.55 and not _CHOICES.search(effect)


def absolute(hooks: list[dict], obj, database: CardDatabase) -> list[dict]:
    """Library hooks made ready for one permanent: its controller put back where the library says "its
    controller", and each script marked trusted or not."""
    ready = []
    for hook in hooks:
        made = {k: (obj.controller if v == "its controller" else v) for k, v in hook.items() if k not in ("script_seen", "script_revoked", "scripted")}
        if hook.get("script"):
            made["scripted"] = script_trusted(printed(obj, database), hook)
        ready.append(made)
    return ready


# Keyword abilities that are triggered abilities of the permanent that has them: each is an ability a hook must stand for.
TRIGGER_KEYWORDS = frozenset("""prowess exalted annihilator evolve extort mentor training melee myriad flanking bushido rampage afflict
    afterlife renown ingest dethrone undying persist exploit fabricate decayed firebending echo vanishing fading modular enlist poisonous
    ward soulshift mobilize backup""".split()) | {"battle cry", "cumulative upkeep", "living weapon"}


_TRIGGER_LINE = re.compile(r"(?:[A-Z][\w' ,-]* — )?(?:When|Whenever|At the beginning of)\b")


# Triggers that are no permanent's hook: from the stack, a hand or a graveyard; and triggered mana abilities, which use no stack.
_NOT_A_HOOK = re.compile(r"\bthis card\b|\byou cast this spell\b|\byou cycle\b|\btaps? an? [\w ]+ for (?:mana|\{)", re.I)


def trigger_abilities(card) -> int:
    """How many triggered abilities a card's text gives the permanent, counted without reading what they do: its ability
    lines that begin "When", "Whenever" or "At the beginning of" (after an ability word, reminder text removed), and its
    keywords that are triggers. Of a card with several faces, the front."""
    count = 0
    for line in (re.sub(r"\([^)]*\)", "", line).strip() for line in card.front.oracle_text.splitlines()):
        if _TRIGGER_LINE.match(line):
            count += 0 if _NOT_A_HOOK.search(line.split(",")[0]) else 1
        elif ":" not in line:  # a line of keywords; an activated ability that grants one is no trigger of this permanent
            words = [re.match(r"\s*([a-z]+(?: [a-z]+)?)", part.lower()) for part in re.split(r"[,;]", line)]
            count += sum(1 for m in words if m and (m[1] in TRIGGER_KEYWORDS or m[1].split()[0] in TRIGGER_KEYWORDS))
    return count


# A replacement effect as a card states it: "If <something> would <happen>, <something else happens> instead."
_REPLACES = re.compile(r"\bIf\b[^.]*\bwould\b[^.]*\binstead\b")


def replacement_effects(card) -> int:
    """How many replacement effects a card's text gives the permanent, counted without reading what they do: the
    sentences of the form "If ... would ..., ... instead" in its lines that are neither an activated ability nor a
    triggered one (there the sentence is part of what the ability does when it resolves), reminder text removed. Each
    is something a hook must say: as data where it only changes an amount, so that the table applies it, and as its
    words where it does not. The Water Crystal's was kept as words alone for a whole game, and every rad trigger the
    table resolved milled four cards too few. Of a card with several faces, the front."""
    count = 0
    for line in (re.sub(r"\([^)]*\)", "", line).strip() for line in card.front.oracle_text.splitlines()):
        if not _TRIGGER_LINE.match(line) and ":" not in line.split('"')[0] and not _NOT_A_HOOK.search(line):
            count += len(_REPLACES.findall(line))
    return count


def _hookless(text: str, keywords, name: str = "") -> bool:
    """Whether this text has nothing in it a hook could say. Every line is one of: keywords, none of them a trigger; an
    activated ability, which its player uses by hand; or how the permanent itself enters ("This land enters tapped unless
    ...", "As this land enters, you may pay 2 life"), which was over when it arrived. Anything else may be a trigger or
    an effect on other things, and is the auditor's to read."""
    known = {str(k).lower() for k in keywords} - TRIGGER_KEYWORDS
    itself = "|".join(re.escape(n) for n in {name, name.split(",")[0]} if n)
    enters = re.compile(rf"(?:As )?(?:this \w+{'|' + itself if itself else ''}) enters\b", re.I)
    for line in (re.sub(r"\([^)]*\)", "", line).strip() for line in text.splitlines()):
        if not line or enters.match(line) or (":" in line.split('"')[0] and not _TRIGGER_LINE.match(line)):
            continue
        if not all(any(part.strip().lower().startswith(k) for k in known) for part in re.split(r"[,;]", line)):
            return False
    return True


def _incomplete(card, hooks: list[dict]) -> str | None:
    """What a card's hooks lack, or None: fewer triggers written than its text has, or fewer replacement effects (a
    hold counts as one: it is how an effect that replaces a whole step is written)."""
    printed, written = trigger_abilities(card), sum(1 for h in hooks if h.get("kind") in ("event_trigger", "step_trigger"))
    replaces, replaced = replacement_effects(card), sum(1 for h in hooks if h.get("kind") in ("replacement", "hold"))
    lacks = ([f"its text has {printed} triggered abilities and {written} are written"] if written < printed else []) \
        + ([f"its text has {replaces} replacement effect(s) (\"If ... would ..., ... instead\") and {replaced} are written as hooks of kind "
            "replacement"] if replaced < replaces else [])
    return "; ".join(lacks) or None


def names_a_player(hook: dict, names: list[str], own: str) -> str | None:
    """The player a hook's text names, where it should speak as the card does: by a seat's number or by a seat's name that is
    no word of the card itself. Such a hook reads wrongly on every other copy of the card ("Wilhelt draws a card")."""
    text = str(hook.get("text", ""))
    if found := re.search(r"\bseat \d+\b", text, re.I):
        return found[0]
    return next((name for name in names if re.search(rf"\b{re.escape(name)}\b", text) and not re.search(rf"\b{re.escape(name)}\b", own)), None)


def needs_nothing_written(card, known_hooks: dict) -> bool:
    """A card the auditor has nothing to write down for: it only taps for mana or has keywords the
    table is already told, or every hook an auditor wrote for it before is one the table handles."""
    if enters_as_a_copy(card):
        return False  # what it copies is chosen as it resolves, and its hooks are that thing's
    if any(h.get("script") and h.get("script_seen", 0) < 2 and not h.get("script_revoked") for h in known_hooks.get(card.name, [])):
        return False  # its script is waiting for a second opinion, which only an audit can give
    if card.name in known_hooks:
        # Every trigger must be one the table can offer by itself, and there must be as many as the card's text has: Aang, the
        # Last Airbender was "known" by its Lesson trigger alone, so its casts went unaudited and its enters trigger was never found.
        return all(h.get("kind") in ("step_trigger", "hold") or (h.get("kind") == "event_trigger" and (h.get("on") or {}).get("event"))
                   or ledger.expressed(h) for h in known_hooks[card.name]) and _incomplete(card, known_hooks[card.name]) is None
    keywords = {k.lower() for k in card.keywords}
    for line in (re.sub(r"\([^)]*\)", "", line).strip() for face in card.faces for line in face.oracle_text.splitlines()):
        if not line or re.fullmatch(r"\{T\}: Add [^.]*\.", line):
            continue
        if not all(part.strip().lower() in keywords for part in re.split(r"[,;]", line)):
            return False
    return True
