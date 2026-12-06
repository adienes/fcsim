"""Index activated abilities whose mana cost a reducer could take to {0}, and tag what they give.

usage: uv run python combos/cost-reducers/scripts/abilities.py [--max-generic N] [--tags mana,untap,...]
         [--types artifact,creature,land,...] [--allow-tap] [--json OUT] [--tokens]

An ability qualifies when its cost has only generic mana (no coloured, colourless or snow symbol)
of at most --max-generic (default 3), or {X} plus at most that much, and (unless --allow-tap) no
{T} in the cost. Each ability is tagged by effect: mana, untap, token, counter, copy, draw, return,
transform, pump, tap, attach. Restrictions are recorded: once-each-turn, sorcery, sacrifice-self,
other non-mana costs. With --tokens, token objects in the data (layout token) are included.
"""
import gzip, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data/scryfall/oracle-cards.jsonl.gz"

TAGS = {
    "mana": r"\badd \{|\badd (?:one|two|three|x|an amount)\b|mana of any",
    "untap": r"\buntap\b",
    "token": r"\bcreate\b",
    "counter": r"\bput (?:a|an|one|two|x|\w+) [^.]*counters?\b|\bproliferate\b",
    "copy": r"\bcopy\b",
    "draw": r"\bdraws? (?:a|two|three|x|that many)? ?cards?\b",
    "return": r"\breturn\b",
    "transform": r"\btransform\b",
    "pump": r"gets? \+\d+/\+\d+|gets? \+x/",
    "tap": r"\btap target\b",
    "damage": r"\bdeals? \d+ damage|\bdeals? x damage|loses? \d+ life",
    "life": r"\bgain \d+ life",
    "blink": r"\bexile [^.]*return",
    "attach": r"\battach",
}


def faces(c):
    if c.get("card_faces"):
        for f in c["card_faces"]:
            yield f.get("name", c["name"]), f.get("type_line", ""), f.get("oracle_text") or ""
    else:
        yield c["name"], c.get("type_line", ""), c.get("oracle_text") or ""


def strip_reminder(text):
    return re.sub(r"\([^)]*\)", "", text)


def parse_cost(cost):
    syms = re.findall(r"\{([^}]+)\}", cost)
    generic, x, colored, tap = 0, False, [], False
    for s in syms:
        if s.isdigit():
            generic += int(s)
        elif s == "X":
            x = True
        elif s in ("T", "Q"):
            tap = True
        else:
            colored.append(s)
    rest = re.sub(r"\{[^}]+\}", "", cost).strip(" ,")
    return generic, x, colored, tap, rest


def abilities(text):
    for line in strip_reminder(text).split("\n"):
        line = line.strip()
        # strip ability words / keyword prefixes like "Channel — " or "Equip {1}" forms
        m = re.match(r"^(?:[A-Z][\w' ]+ — )?(.+?):\s(.+)$", line)
        if not m:
            km = re.match(r"^(Equip|Cycling|Ninjutsu|Unearth|Scavenge|Embalm|Eternalize|Outlast|Level up|Reconfigure|Fortify)(?: [^{]*)? ((?:\{[^}]+\})+)", line)
            if km:
                yield km.group(2), f"{km.group(1)} (keyword)"
            continue
        cost, eff = m.group(1), m.group(2)
        if "{" not in cost and not re.search(r"\b(sacrifice|discard|exile|remove|pay|tap|untap)\b", cost, re.I):
            continue
        yield cost, eff


def main():
    a = sys.argv
    maxg = int(a[a.index("--max-generic") + 1]) if "--max-generic" in a else 3
    want = set(a[a.index("--tags") + 1].split(",")) if "--tags" in a else None
    types = a[a.index("--types") + 1].split(",") if "--types" in a else None
    allow_tap = "--allow-tap" in a
    rows = []
    for line in gzip.open(DATA, "rt"):
        c = json.loads(line)
        is_token = c.get("layout") in ("token", "double_faced_token")
        if is_token and "--tokens" not in a:
            continue
        if not is_token and c.get("legalities", {}).get("commander") != "legal":
            continue
        for fname, tline, text in faces(c):
            if types and not any(t in tline.lower() for t in types):
                continue
            for cost, eff in abilities(text):
                g, x, col, tap, rest = parse_cost(cost)
                if col or g > maxg or (tap and not allow_tap):
                    continue
                if g == 0 and not x and not rest:
                    continue  # already free
                if g == 0 and not x:
                    continue  # no mana to reduce
                el = eff.lower()
                tags = [t for t, rx in TAGS.items() if re.search(rx, el)]
                if want and not (want & set(tags)):
                    continue
                lim = []
                if re.search(r"only once each turn|only once\b", el): lim.append("once/turn")
                if "only as a sorcery" in el: lim.append("sorcery")
                if re.search(r"sacrifice (this|~|" + re.escape(fname.split(",")[0]) + ")", cost, re.I): lim.append("sac-self")
                rows.append({"name": c["name"], "face": fname, "type": tline, "token": is_token,
                             "cost": cost, "generic": g, "x": x, "tap": tap, "rest": rest, "effect": eff,
                             "tags": tags, "limits": lim, "ci": "".join(c.get("color_identity", [])) or "C",
                             "usd": (c.get("prices") or {}).get("usd")})
    if "--json" in a:
        Path(a[a.index("--json") + 1]).write_text(json.dumps(rows, indent=1))
    for r in rows:
        print(f"{r['name'][:34]:<34} {'TOK ' if r['token'] else ''}{r['type'][:26]:<26} [{r['ci']}] {r['cost']:<24} {','.join(r['tags']):<16} {','.join(r['limits'])} | {r['effect'][:120]}")
    print(len(rows), "abilities", file=sys.stderr)


if __name__ == "__main__":
    main()
