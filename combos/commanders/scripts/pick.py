"""Pick commanders whose own text is a repeatable loop half (no once-per-turn limit on that part).

usage: python3 -I pick.py [--max-rank N]   prints rank<TAB>name<TAB>ci<TAB>reasons
"""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from tag_commanders import load

STRONG = {
    "untap-other": r"(\{t\}|\{q\})[^:]*: untap (another|target|two|up to)",
    "untap-paid": r"\{[^t}]*\}[^:]*: untap (~|target|another|all)",
    "untap-trigger": r"whenever [^.]*, untap (~|target|it|that|each|all|another|up to)",
    "untap-self-trigger": r"whenever [^.]*, [^.]*untap ~",
    "mana-x": r"add (x|an amount|that much|mana equal)",
    "mana-per": r"add [^.]*for each",
    "mana-2plus": r"\{t\}[^:]*: add (\{[^}]+\}){2,}|\{t\}[^:]*: add (two|three) mana",
    "mana-trigger": r"whenever [^.]*, (you may )?(add|create a treasure|create two treasure)",
    "grant-mana": r"(have|has) \"[^\"]*\{t\}: add",
    "grant-untap": r"(have|has) \"[^\"]*untap",
    "abil-cost": r"abilit(y|ies)[^.]*cost[^.]*less|cost[^.]*less to activate",
    "copy-abil": r"copy (target|that|it)[^.]*abilit|copy (target|that) (activated|triggered)",
    "copy-spell-trigger": r"whenever [^.]*cast[^.]*, copy",
    "counter-trigger": r"whenever (one or more )?[^.]*counters? (is|are) put",
    "q": r"\{q\}",
}
LIMIT = r"only once each turn|first time each turn|triggers only once|activate only once|do this only once|once during each|second spell each turn|first spell each turn"


def main():
    max_rank = int(sys.argv[sys.argv.index("--max-rank") + 1]) if "--max-rank" in sys.argv else 20000
    rows = []
    for c, t, tags in load():
        rank = c.get("edhrec_rank") or 10**6
        if rank > max_rank:
            continue
        reasons = []
        for line in t.split("\n"):
            if re.search(LIMIT, line):
                continue
            for k, rx in STRONG.items():
                if re.search(rx, line) and k not in reasons:
                    reasons.append(k)
        if reasons:
            rows.append((rank, c["name"], "".join(c.get("color_identity", [])), reasons))
    rows.sort()
    for r in rows:
        print(f"{r[0]}\t{r[1]}\t{r[2]}\t{','.join(r[3])}")
    print(len(rows), file=sys.stderr)


if __name__ == "__main__":
    main()
