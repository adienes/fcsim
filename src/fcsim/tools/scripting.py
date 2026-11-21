"""Whether a waiting trigger can be given a script, said before anybody offers one.

The table refuses a script for an ability whose text speaks of a target, of the enchanted or equipped permanent or of
a choice, for a trigger put on the stack with targets, and for a script outside its vocabulary. All of that is decided
from the trigger's text and the script alone, so a player need never find it out by being refused: one pilot offered a
script for the same targeted trigger six times in a game and was refused six times. The briefing and the trigger
question mark each waiting trigger "script: yes" or "script: no" from `refusal`, and a script the table would refuse is
left out of the call before it is made.

What makes an ability unscriptable is the table's own to say (`fcsim.table.scripts.unscriptable`); tests/test_triggers.py
holds this module to what the table actually refuses.
"""

from __future__ import annotations

import re

from ..table import scripts


# The operations a player's script may use, as a tool description and a question both give them: the operations and their
# fields are the table's own to list (`scripts.signatures`), and what each may hold is checked by it (`scripts.problem`).
VOCABULARY = (scripts.signatures() + ". A delay's `script`, never empty or left out, is what the table does at that step. `what` is "
              "\"self\" (the permanent the ability is on) or \"token\" (what this script created); `token` is {name, types, power, toughness, text}; `on` is a "
              "`what`, \"each_creature_you_control\", \"each_other_creature_you_control\" or a player; a player (`who`) is \"you\", \"each_opponent\", "
              "\"each_player\" or, for a trigger about one thing, \"that_player\" (who lost the life, was dealt the damage, cast the spell); a `count` may be "
              "\"that_many\" and a `delta` \"that_many\" or \"minus_that_many\" for the amount it was about; `add` is mana (\"RR\") and `until` how long it lasts "
              "(\"end_of_combat\", \"end_of_turn\"); `to` is battlefield, graveyard, exile, hand or command")


def refusal(text: str, script=None, targets=None) -> str | None:
    """Why the table would refuse a script for a trigger with this text, or None if it would take one. With `script` and
    `targets`, why it would refuse this script on this call."""
    if targets:
        return "a trigger with targets is resolved by hand"
    if scripts.payer_choice(text):
        return "the payer must decide whether to spend mana"
    named = scripts.unscriptable(text)
    if named:
        return f"its text speaks of \"{named}\", which a script cannot name"
    if script is not None and (wrong := scripts.problem(scripts.shaped(script))) is not None:
        return f"that is not a script the table can run ({wrong})"
    return None


def mark(text: str) -> str:
    """What a player is told about a waiting trigger: whether a script may resolve it."""
    why = refusal(text)
    return "script: yes" if why is None else f"script: no ({why}: resolve it by hand)"


# Words by which an ability's own text narrows when it triggers, in ways no pattern over the table's events can check.
_NARROWS = re.compile(r"\b(except|unless|if|only|other than|for the first time|first|second|third|during|as long as|each turn|this turn)\b", re.I)


def unchecked(text: str) -> str | None:
    """The condition in a trigger's text that the table did not check when it offered the trigger, or None.

    The table offers a trigger when what happened fits the pattern written for it, and a pattern cannot say "except the
    first one they draw in each of their draw steps" or "if you cast it". One game's Orcish Bowmasters was put on the
    stack for the first card of a draw step: the offer never said that the exception was the player's to check. The
    condition is the ability's text up to its first comma, with an "if" clause that follows it at once."""
    ability = re.sub(r"\([^)]*\)", "", str(text).split(" (because ")[0])
    head, _, rest = ability.partition(", ")
    clauses = [head] + ([rest.partition(", ")[0]] if rest.lower().startswith("if ") else [])
    found = next((c[m.start():].strip() for c in clauses if (m := _NARROWS.search(c))), None)
    return found.rstrip(".") if found else None


def line(trigger: dict) -> str:
    """A waiting trigger as a player is shown it: its handle and text, whether a script may resolve it, and the condition
    in its text that is the player's to check, unless that is an exception the trigger's pattern already made."""
    check = unchecked(trigger["text"])
    if check and trigger.get("excepted") and check.lower().startswith("except"):
        check = None  # the pattern it was offered on carried that exception, so the table did check it
    return f"- [{trigger['handle']}] {trigger['text']} | {mark(trigger['text'])}" \
        + (f" | the table did not check \"{check}\": check it against what happened, and decline the trigger if it fails" if check else "")
