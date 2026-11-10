"""The cards a text speaks of, and the sentences that name them: what code can check of a primer or a guide.

A primer is prose a model wrote, and the one thing code can hold it to is the cards it names: each must be in the list
the pilot will play. A card's name is found as the card data spells it; a one-word name is far more often a word of the
sentence than the card, and is taken for the card only where it can hardly be anything else (`cards_meant`). The
sentences that name a card are found so that exactly those can be taken out when the card leaves the list
(`sentences_naming`, `without_sentences`). No model is asked anything here.
"""

from __future__ import annotations

import re

from ..cards import CardDatabase

TAG = re.compile(r"\s*\[((?:[A-Z]\d+|seed)(?:,\s*(?:[A-Z]\d+|seed))*)\]\s*$")   # the ids a guide's bullet ends with: `[G004]`, `[L001, L003]`, `[seed]`


def _named(text: str, database: CardDatabase) -> list[tuple[int, int, str]]:
    """Every place a text has a card's name: (start, end, name), in order. A name is a run of words that is exactly,
    capitals and all, the name of a card or of a card's face in the database, the longest name that fits at each place."""
    by_first: dict[str, list[str]] = {}
    for name in database.names():
        by_first.setdefault(re.match(r"\w+", name)[0] if re.match(r"\w+", name) else name[:1], []).append(name)
    found, skip = [], 0
    for word in re.finditer(r"\w+", text):
        if word.start() < skip:
            continue
        for name in sorted(by_first.get(word[0], ()), key=len, reverse=True):
            end = word.start() + len(name)
            if text.startswith(name, word.start()) and not text[end:end + 1].isalnum():
                found.append((word.start(), end, name))
                skip = end
                break
    return found


def vocabulary(guide: str) -> frozenset[str]:
    """The words a general guide uses as words: every word it writes without a capital. A guide to playing well has the
    vocabulary a primer is written in (ramp, lands, attacking, answers), and each of those is some card's name. What
    it only ever writes with a capital (Farewell, Miirym) is a name, and is not among them."""
    return frozenset(re.findall(r"(?<![\w'])[a-z]+(?![\w'])", guide))


def cards_named(text: str, database: CardDatabase) -> list[str]:
    """The card names a text has in it, each once, in the order met (`_named`). A one-word name among them (Ramp, Lands,
    Attacking, X) is far more often a word of the sentence than the card: `cards_meant` tells the two apart."""
    return list(dict.fromkeys(name for _, _, name in _named(text, database)))


_BETWEEN_LISTED = re.compile(r"\s*(?:,\s*(?:and\b|or\b)?|/|\+|&|\band\b|\bor\b)\s*")   # what stands between two things in a list
_ENDS_A_SENTENCE = ".!?:;-–—•"


def _mid_sentence(text: str, start: int) -> bool:
    """Whether the word at `start` has a sentence going on before it: on its line and not in a heading, something stands
    before it, quotes and emphasis aside, that does not end a sentence or begin a bullet. A capital there is a name's."""
    line = text[text.rfind("\n", 0, start) + 1:start]
    before = line.rstrip(" *_\"'“‘([")
    return bool(before) and not line.lstrip().startswith("#") and before[-1] not in _ENDS_A_SENTENCE


def cards_meant(text: str, database: CardDatabase, *, common: frozenset[str] = frozenset()) -> list[str]:
    """The cards a text speaks of, each once, in the order met (`meant`)."""
    return list(dict.fromkeys(name for _, _, name in meant(text, database, common)))


def meant(text: str, database: CardDatabase, common: frozenset[str] = frozenset()) -> list[tuple[int, int, str]]:
    """Every place a text speaks of a card: (start, end, name). A name of two words or more is its card. A one-word name
    is taken for the card only where it can hardly be anything else:

    - it stands in a list beside a card ("Sol Ring, Opt and Ponder"), with a comma, "and", "or", a slash or a plus between; or
    - it is written with a capital in the middle of a sentence ("hold Farewell until"), and is not one of `common`, the
      words a writer of such texts uses as words: `GenericGuide.vocabulary`.

    A sentence's first word, a heading and a bullet's first word prove nothing, since every word has a capital there.
    And a one-word name is a card here only if a Commander deck could hold it: the card data also has "Dragons", "Zombies"
    and "Zuko" (theme cards of a draft product), "X" and "Rift" (playtest cards), which no primer means."""
    def playable(name: str) -> bool:
        card = database.find(name)
        return card is not None and card.legality != "not_legal"
    found = [(start, end, name) for start, end, name in _named(text, database) if " " in name or playable(name)]
    meant = [" " in name or (name[:1].isupper() and name.casefold() not in common and _mid_sentence(text, start)) for start, _, name in found]
    changed = True
    while changed:  # a list of one-word names is carried along from whichever of them is known to be a card
        changed = False
        for index in range(len(found)):
            beside = [n for n in (index - 1, index + 1) if 0 <= n < len(found) and meant[n]
                      and _BETWEEN_LISTED.fullmatch(text[found[min(index, n)][1]:found[max(index, n)][0]])]
            if not meant[index] and beside:
                meant[index] = changed = True
    return [place for place, is_card in zip(found, meant, strict=True) if is_card]


_BULLET = re.compile(r"(\s*(?:[-*+]|\d+[.)])\s+)(.*)$")
_SENTENCE_END = re.compile(r"(?<=[.!?])[*_\"”')\]]*\s+")


def sentences_naming(text: str, places: list[tuple[int, int, str]]) -> list[dict]:
    """The sentences of a text in which any of `places` (start, end, name) falls: for each, its line (from 1), the span it
    takes in the text, what it says and the names in it. A line is a bullet or a line of prose, and its sentences end at a
    full stop, a question mark or an exclamation mark; a heading is one sentence. The marker of a bullet and the lesson
    tags that end it (`[L003]`) belong to no sentence."""
    found, offset = [], 0
    for number, line in enumerate(text.split("\n"), 1):
        bullet = _BULLET.match(line)
        start = offset + (len(bullet[1]) if bullet else 0)
        body = line[start - offset:]
        tag = TAG.search(body)
        body = body[:tag.start()] if tag else body
        cuts = [0, *(m.end() for m in _SENTENCE_END.finditer(body) if not line.lstrip().startswith("#")), len(body)]
        for begin, end in zip(cuts, cuts[1:], strict=False):
            names = list(dict.fromkeys(name for at, to, name in places if start + begin <= at and to <= start + end))
            if names and body[begin:end].strip():
                found.append({"line": number, "span": [start + begin, start + end], "text": body[begin:end].strip(), "cards": names})
        offset += len(line) + 1
    return found


def without_sentences(text: str, sentences: list[dict]) -> str:
    """The text with those sentences taken out, and nothing else changed: a bullet or a line left with no sentence goes
    with them, a heading is never taken out, and nothing is written in their place."""
    lines, offset, kept = text.split("\n"), 0, []
    for number, line in enumerate(lines, 1):
        mine = [s for s in sentences if s["line"] == number]
        if not mine or line.lstrip().startswith("#"):
            kept.append(line)
        else:
            for sentence in sorted(mine, key=lambda s: -s["span"][0]):
                line = line[:sentence["span"][0] - offset] + line[sentence["span"][1] - offset:]
            bullet = _BULLET.match(line)
            body = (bullet[2] if bullet else line)
            if TAG.sub("", body).strip(" *_"):
                kept.append(re.sub(r"\s+(\[[^\]]*\])\s*$", r" \1", line.rstrip()))
        offset += len(lines[number - 1]) + 1
    return "\n".join(kept)
