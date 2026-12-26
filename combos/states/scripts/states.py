"""Count state mechanics: cards with each state, cards that change it on demand, cards that trigger on the change.

usage: python3 -I states.py            # counts per mechanic
       python3 -I states.py MECH ROLE  # list cards (ROLE: has, change, trigger, reset), MECH as in TAGS
"""
import re, sys
sys.path.insert(0, __file__.rsplit("/", 3)[0] + "/lib")
from cards import load_as_printed as load

R = lambda p: re.compile(p, re.I | re.S)
TAGS = {
    "transform": {
        "has": lambda c, t: c.get("layout") in ("transform", "meld") or "Transform" in c.get("keywords", []),
        "change": R(r"(transform (target|another|each|up to|all|a |any|it\b|that)|\{[^}]*\}[^.\n]*: transform|: transform ~|transform (this|~)|may transform|then transform|you may transform)"),
        "trigger": R(r"(whenever [^.\n]*transforms|when [^.\n]*transforms|transforms into|enters or transforms)"),
    },
    "daynight": {
        "has": lambda c, t: bool({"Daybound", "Nightbound"} & set(c.get("keywords", []))) or bool(re.search(r"it becomes (day|night)|if it'?s (day|night)", t, re.I)),
        "change": R(r"(it becomes (day|night)|becomes (day|night) (?!or)|day becomes night|night becomes day)(?![^.]*whenever)"),
        "trigger": R(r"whenever (day becomes night|night becomes day|it becomes (day|night))"),
    },
    "saga": {
        "has": lambda c, t: "Saga" in c.get("type_line", ""),
        "change": R(r"(lore counter|proliferate|read ahead|final chapter)"),
        "trigger": R(r"(chapter|lore counter|whenever [^.\n]*saga)"),
    },
    "class": {
        "has": lambda c, t: "Class" in c.get("type_line", "").split("—")[0] or c.get("layout") == "class",
        "change": R(r"(class level|gain a level|level of|becomes level)"),
        "trigger": R(r"(when [^.\n]*becomes level|whenever [^.\n]*class)"),
    },
    "room": {
        "has": lambda c, t: "Room" in c.get("type_line", ""),
        "change": R(r"(lock or unlock|unlock (a|target|each|that)|lock (a|target|that|each)|locked door)"),
        "trigger": R(r"(when you unlock|whenever you unlock|whenever [^.\n]*door)"),
    },
    "case": {
        "has": lambda c, t: "Case" in c.get("type_line", "").split("—")[0] or c.get("layout") == "case",
        "change": R(r"(becomes solved|solve |is solved|unsolved)"),
        "trigger": R(r"(when [^.\n]*solved|whenever [^.\n]*solve)"),
    },
    "leveler": {
        "has": lambda c, t: c.get("layout") == "leveler" or "Level Up" in c.get("keywords", []),
        "change": R(r"(level counter|level up)"),
        "trigger": R(r"(whenever [^.\n]*level counter|whenever you level)"),
    },
    "station": {
        "has": lambda c, t: "Spacecraft" in c.get("type_line", "") or "Station" in c.get("keywords", []),
        "change": R(r"(station|charge counter)"),
        "trigger": R(r"(whenever [^.\n]*station|whenever [^.\n]*charge counter|becomes stationed)"),
    },
    "dungeon": {
        "has": lambda c, t: bool(re.search(r"venture into|initiative|complete(d)? (a|that|the) dungeon|dungeon", t, re.I)),
        "change": R(r"(venture into|take the initiative)"),
        "trigger": R(r"(whenever you venture|whenever you complete|whenever you take the initiative|room abilit|whenever [^.\n]*dungeon)"),
    },
    "monarch": {
        "has": lambda c, t: "monarch" in t.lower(),
        "change": R(r"becomes? the monarch"),
        "trigger": R(r"whenever (you|a player|an opponent) becomes? the monarch"),
    },
    "ring": {
        "has": lambda c, t: "the ring tempts" in t.lower(),
        "change": R(r"the ring tempts you"),
        "trigger": R(r"whenever the ring tempts you|whenever you choose a creature as your ring-bearer"),
    },
    "facedown": {
        "has": lambda c, t: bool({"Morph", "Megamorph", "Disguise", "Manifest", "Cloak", "Manifest dread"} & set(c.get("keywords", []))),
        "change": R(r"(turn [^.\n]*face (up|down)|manifest|cloak)"),
        "trigger": R(r"(is turned face up|are turned face up|turned face up)"),
    },
    "monstrous": {
        "has": lambda c, t: "Monstrosity" in c.get("keywords", []),
        "change": R(r"monstrosity|monstrous"),
        "trigger": R(r"(becomes monstrous|whenever [^.\n]*monstrous)"),
    },
    "flip": {
        "has": lambda c, t: c.get("layout") == "flip",
        "change": R(r"\bflip (it|~|target)"),
        "trigger": R(r"when [^.\n]*flips"),
    },
    "speed": {
        "has": lambda c, t: "Start your engines!" in c.get("keywords", []) or "max speed" in t.lower(),
        "change": R(r"speed increases|increase your speed"),
        "trigger": R(r"whenever your speed"),
    },
    "battle": {
        "has": lambda c, t: "Battle" in c.get("type_line", ""),
        "change": R(r"defense counter"),
        "trigger": R(r"(is defeated|whenever [^.\n]*battle)"),
    },
    "crewed": {
        "has": lambda c, t: "Crew" in c.get("keywords", []),
        "change": R(r"(becomes crewed|crews? a vehicle|crew)"),
        "trigger": R(r"(becomes crewed|whenever [^.\n]*crews)"),
    },
    "phasing": {
        "has": lambda c, t: "phase" in t.lower(),
        "change": R(r"phases? (out|in)"),
        "trigger": R(r"whenever [^.\n]*phases? (in|out)"),
    },
}


def main():
    cards = load()
    args = sys.argv[1:]
    if args:
        mech, role = args[0], args[1]
        tg = TAGS[mech][role]
        for c in cards:
            t = c["_text"]
            ok = tg(c, t) if callable(tg) and not hasattr(tg, "search") else bool(tg.search(t))
            if ok:
                print(f"{c.get('edhrec_rank') or 99999:>6} {c['name']} [{''.join(c.get('color_identity', []))}] {c.get('mana_cost','')}  | {t[:300].replace(chr(10),' / ')}")
        return
    for mech, d in TAGS.items():
        n = {}
        for role, tg in d.items():
            cnt = 0
            for c in cards:
                t = c["_text"]
                ok = tg(c, t) if not hasattr(tg, "search") else bool(tg.search(t))
                cnt += ok
            n[role] = cnt
        print(f"{mech:10} " + "  ".join(f"{k}={v}" for k, v in n.items()))


if __name__ == "__main__":
    main()
