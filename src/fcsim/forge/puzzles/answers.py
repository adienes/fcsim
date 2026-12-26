"""What can be said to a question of a puzzle's game, in an order that does not depend on Forge's sets."""

from __future__ import annotations

import itertools
import json
import math
import random
import re
from collections.abc import Iterator, Mapping

MOST_COMBATS = 1500  # ways to block that are tried
MOST_QUESTIONS = 200  # in one game; a win further off than that is not looked for
OUT_OF_THE_WAY = 1e6  # how far from won a play looks beside one that is known to win if nobody resists
MOST_REPLIES = 60  # answers tried to one question


class TooWide(RuntimeError):
    """An opponent has more answers to a question than are tried."""


NUMBERED = re.compile(r" #\d+(?= \(attacking|,|$)")  # as the bridge tells attackers apart that read the same


def said(frame: Mapping, reply: Mapping) -> str:
    """An answer by what it says, the same whatever the options' order."""
    if "number" in reply:
        return str(reply["number"])
    if frame.get("groups"):
        return " / ".join(sorted(f"{g['label']}: {frame['options'][i]['label']}" for g, i in zip(frame["groups"], reply["choices"], strict=True)))
    labels = [frame["options"][i]["label"] for i in reply["choices"]]
    return " / ".join(labels if frame.get("ordered") else sorted(labels))


def picks(options: list[dict], room: list[int], n: int) -> Iterator[list[int]]:
    """The different ways to choose `n` of the options, each up to `room` times and those that say the same being one: the
    first options before the others."""
    alike: dict[str, list[int]] = {}
    for i, o in enumerate(options):
        alike.setdefault(o["label"], []).extend([i] * room[i])
    kinds = list(alike.values())
    after = [sum(map(len, kinds[k:])) for k in range(len(kinds) + 1)]

    def rest(k: int, n: int) -> Iterator[list[int]]:
        if n == 0:
            yield []
        elif n <= after[k]:
            for some in range(min(n, len(kinds[k])), -1, -1):
                for more in rest(k + 1, n - some):
                    yield kinds[k][:some] + more

    return rest(0, n)


def orders(options: list[dict], room: list[int], n: int) -> Iterator[list[int]]:
    """The different ways to put `n` of the options in order, each up to `room` times and those that say the same being one."""
    alike: dict[str, list[int]] = {}
    for i, o in enumerate(options):
        alike.setdefault(o["label"], []).extend([i] * room[i])

    def rest(used: tuple[int, ...], n: int) -> Iterator[list[int]]:
        if n == 0:
            yield []
            return
        for k, same in enumerate(alike.values()):
            if used[k] < len(same):
                for more in rest((*used[:k], used[k] + 1, *used[k + 1:]), n - 1):
                    yield [same[used[k]], *more]

    return rest((0,) * len(alike), n)


def spread(ways: list[list[int]], most: int) -> list[list[int]]:
    """At most `most` of them, of every number of cards: the first and the last, and evenly between."""
    sizes: dict[int, list[list[int]]] = {}
    for way in ways:
        sizes.setdefault(len(way), []).append(way)
    left, kept = most, []
    for k, some in enumerate(sorted(sizes.values(), key=len)):  # what the small ones do not need goes to the others
        n = max(1, min(len(some), left // (len(sizes) - k)))
        left -= n
        kept += some if n == len(some) else [some[round(i * (len(some) - 1) / max(1, n - 1))] for i in range(n)]
    chosen = {tuple(way) for way in kept}
    return [way for way in ways if tuple(way) in chosen]


def as_done(did: list[tuple[str, str]]) -> str:
    """An attack or a block as what tells it from others. Of attackers that read the same, which the bridge numbers ("Block Bear
    Cub 2/2 #2"), it does not matter which one is blocked, but it does whether two blockers share one."""
    on: dict[str, list[str]] = {}
    for who, what in did:
        on.setdefault(what if NUMBERED.search(what) else f"{who}: {what}", []).append(who)
    return json.dumps(sorted((NUMBERED.sub("", what), sorted(who)) for what, who in on.items()))


def some_fights(frame: Mapping, per: list[list[int]], most: int) -> list[dict]:
    """At most `most` ways to block, or to attack, where there are too many to try: a third with an attacker for each as far as
    they go round, a third drawn at random, then one creature alone, and nobody. The same ones in whatever order the options
    are listed. `per`: what each creature may do, to stay out of it being the last."""
    options, rng = frame["options"], random.Random(0)
    label = [frame["groups"][n]["label"] for n in range(len(per))]
    does = [sorted(may[:-1], key=lambda i: options[i]["label"]) for may in per]
    who = sorted(range(len(per)), key=lambda n: (label[n], [options[i]["label"] for i in does[n]]))
    out = [may[-1] for may in per]
    found: dict[str, dict] = {}

    def add(did: Mapping[int, int]) -> None:
        way = [did.get(n, out[n]) for n in range(len(per))]
        found.setdefault(as_done([(label[n], options[i]["label"]) for n, i in enumerate(way)]), {"choices": way})

    for _ in range(most):  # two that come out alike are one
        if len(found) >= most // 3:
            break
        did: dict[int, int] = {}
        for n in rng.sample(who, len(who)):
            taken = {options[i]["label"] for i in did.values()}
            if free := [i for i in does[n] if options[i]["label"] not in taken]:
                did[n] = rng.choice(free)
        add(did)
    for _ in range(most):
        if len(found) >= 2 * most // 3:
            break
        add({n: rng.choice([*does[n], out[n]]) for n in who})
    alone = [(n, i) for n in who for i in does[n]]
    for n, i in rng.sample(alone, min(len(alone), most - len(found) - 1)):
        add({n: i})
    add({})
    return list(found.values())


def answers(frame: Mapping, *, mine: bool, combats: int = MOST_COMBATS, by_hand: bool = False, most: int = MOST_REPLIES,
            proof: bool = True) -> list[dict]:
    """The different answers to a question, those likeliest to matter first. For the player to move, too many are thinned out (a
    win among them is still a win); for an opponent that would prove nothing, so it is `TooWide`, unless this is no `proof`: who
    defends in play needs a good answer, not every one. `by_hand`: also lands tapped for their mana with nothing to pay yet,
    which are otherwise left to Forge's payer."""
    thin = mine or not proof
    if "number_min" in frame:
        lo, hi = frame["number_min"], frame["number_max"]  # up to 2**31: never written out
        if hi - lo < most:
            return [{"number": n} for n in range(hi, lo - 1, -1)]
        if not thin:
            raise TooWide(frame.get("title", ""))
        return [{"number": n} for n in (*range(hi, hi - most // 2, -1), *range(lo, lo + most // 2))]
    options = frame["options"]
    if frame.get("groups"):
        per: list[list[int]] = []
        for g in frame["groups"]:
            seen: dict[str, int] = {}
            for i, o in enumerate(options):
                if o["group"] == g["group"]:
                    seen.setdefault(o["label"], i)
            per.append(list(seen.values())[1:] + list(seen.values())[:1])  # attack or block before staying back
        alike: dict[tuple[str, ...], list[int]] = {}  # of creatures that are alike it does not matter which does what
        for n, (g, may) in enumerate(zip(frame["groups"], per, strict=True)):
            alike.setdefault((g["label"], *(options[i]["label"] for i in may)), []).append(n)
        if math.prod(math.comb(len(per[who[0]]) + len(who) - 1, len(who)) for who in alike.values()) > 12 * combats and not mine:
            if thin:
                return some_fights(frame, per, most)
            raise TooWide(frame["decision"])
        shares = itertools.product(*(itertools.combinations_with_replacement(range(len(per[who[0]])), len(who)) for who in alike.values()))
        distinct: dict[str, dict] = {}
        for share in itertools.islice(shares, combats if mine else None):
            does = {n: per[n][k] for who, ks in zip(alike.values(), share, strict=True) for n, k in zip(who, ks, strict=True)}
            way = [does[n] for n in range(len(per))]
            distinct.setdefault(as_done([(g["label"], options[i]["label"]) for g, i in zip(frame["groups"], way, strict=True)]), {"choices": way})
            if len(distinct) > combats:
                if thin:
                    return some_fights(frame, per, most)
                raise TooWide(frame["decision"])
        return list(distinct.values())[: most if mine else None]
    if frame["decision"] == "choose_action":
        plays = [i for i, o in enumerate(options) if "action" not in o and (by_hand or not o.get("by_hand"))]
        done = next(i for i, o in enumerate(options) if o.get("action") == "pass")
        return [{"choices": [i]} for i in (*plays, done)]
    lo, hi = int(frame.get("min", 1)), int(frame.get("max", 1))
    once = 1 if any("copies" in o for o in options) else hi  # one mode of Fiery Confluence, three times
    room = [min(hi, o.get("copies", once)) if frame.get("repeats") else 1 for o in options]
    if frame.get("ordered"):  # until 2026-12-24 an opponent's four triggers, or two alike and a third, were put in one order only
        ways = list(itertools.islice((way for n in range(min(hi, sum(room)), lo - 1, -1) for way in orders(options, room, n)), 5_000))
        if len(ways) > most and not thin:
            raise TooWide(frame.get("title", ""))
        few = 6 if lo == sum(room) and most <= MOST_REPLIES else most  # a search tries few orders of its own triggers; a line may name any
        return [{"choices": way} for way in (spread(ways, few) if thin else ways)]
    ways = [way for n in range(min(hi, sum(room)), lo - 1, -1) for way in itertools.islice(picks(options, room, n), 20_000)]
    if "least" in frame:  # creatures to crew with: all of them, or none that is not needed
        worth = [sum(options[i]["worth"] for i in way) for way in ways]
        ways = [way for way, all_told in zip(ways, worth, strict=True) if all_told >= frame["least"]
                and (way == ways[0] or all(all_told - options[i]["worth"] < frame["least"] for i in way))]
    if len(ways) > most:
        if not thin:
            raise TooWide(frame.get("title", ""))
        # until 2026-12-24 these were the first ones, so of eight mana no more than six could be red, and no one discarded nothing
        ways = spread(ways, most)
    return [{"choices": way} for way in ways]


class Sorted:
    """A question with its options, and its groups, in an order of their own, and the way back to the order it was asked in.

    Forge lists cards as they came to where they are, so two ways to one position offer the same things in another order: an
    answer kept as the third option was another answer when the position was come to the other way (2026-12-23)."""

    def __init__(self, frame: Mapping) -> None:
        options, groups = frame.get("options") or [], frame.get("groups") or []
        self.groups = sorted(range(len(groups)), key=lambda i: groups[i]["label"])
        place = {groups[i]["group"]: n for n, i in enumerate(self.groups)}
        self.order = sorted(range(len(options)), key=lambda i: (place.get(options[i].get("group"), -1), options[i]["label"]))
        self.back = {i: n for n, i in enumerate(self.order)}
        self.asis = self.order == list(range(len(options))) and self.groups == list(range(len(groups)))
        self.frame = frame if self.asis else {**frame, "options": [options[i] for i in self.order]} | ({"groups": [groups[i] for i in self.groups]} if groups else {})

    def kept(self, reply: dict) -> dict:
        """An answer to the question as asked, as one to it sorted."""
        if self.asis or "choices" not in reply:
            return reply
        chosen = reply["choices"]
        if self.groups:  # one for each group
            chosen = [chosen[i] for i in self.groups]
        return {**reply, "choices": [self.back[c] for c in chosen]}

    def given(self, reply: dict) -> dict:
        """An answer to the sorted question, as one to it as asked."""
        if self.asis or "choices" not in reply:
            return reply
        chosen = [self.order[c] for c in reply["choices"]]
        if self.groups:
            chosen = [c for _, c in sorted(zip(self.groups, chosen, strict=True))]
        return {**reply, "choices": chosen}


_PLAYED = re.compile(r"(?:Cast|Activate|Play) (.+?)(?= [{]| with | from | [(]|: |$)")


def played_card(word: str) -> str | None:
    """The card an answer plays."""
    found = _PLAYED.match(word)
    return found[1] if found else None


def is_play(frame: Mapping, word: str) -> bool:
    return frame["decision"] == "choose_action" and not word.startswith("Pass")


def doing(frame: Mapping, word: str) -> int:
    """How much an opponent does with an answer: a play is one thing, and each creature that blocks."""
    if frame["decision"] == "choose_action":
        return not word.startswith("Pass")
    return sum("Don't block" not in one for one in word.split(" / ")) if frame["decision"] == "declare_blockers" else 0
