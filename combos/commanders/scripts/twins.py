"""Find commanders that share an ability with another card: a commander that imitates a combo piece.

Each card's text is split into abilities (lines), reminder text dropped, its own name replaced by ~,
and quoted granted abilities ("Creatures you control have "{T}: Add {G}{G}."") added as abilities of
their own. Two keys per ability: exact, and loose (mana symbols, numbers and colour words
replaced by placeholders). A commander ability whose key some other card shares is a twin.

usage: python3 -I twins.py [--loose] [--resource] [--max-rank N]
  --loose     match on the loose key too
  --resource  keep only abilities that touch a loop resource (mana, untap, copy, blink, cost, cast...)
"""
import gzip, json, re, sys, collections
from pathlib import Path

DATA = Path(__file__).resolve().parents[3] / "data/scryfall/oracle-cards.jsonl.gz"

RESOURCE = re.compile(
    r"\badd\b|untap|copy|copies|exile .*return|return .* to the battlefield|costs? \{?\d|less to|"
    r"whenever you cast|treasure|sacrifice|counter on|counters on|whenever .* enters|"
    r"whenever .* dies|becomes tapped|activated abilit|life|token|draw|{q}", re.I)


def faces(c):
    if c.get("card_faces"):
        return c["card_faces"]
    return [c]


def can_be_commander(c):
    f = faces(c)[0]
    tl = f.get("type_line", "")
    types = tl.split("—")[0].split()
    text = c.get("oracle_text") or "\n".join(x.get("oracle_text", "") for x in faces(c))
    if "can be your commander" in text:
        return True
    if "Legendary" not in types:
        return False
    if "Creature" in types:
        return True
    return bool({"Vehicle", "Spacecraft"} & set(tl.split())) and f.get("power") is not None


def norm(text, name):
    names = {name}
    for n in name.split(" // "):
        names.add(n)
        names.add(n.split(",")[0])
    t = re.sub(r"\([^)]*\)", "", text)
    for n in sorted(names, key=len, reverse=True):
        if n:
            t = t.replace(n, "~")
    t = re.sub(r"\bthis (creature|artifact|enchantment|permanent|land|card|vehicle|spacecraft)\b", "~", t, flags=re.I)
    return t


def abilities(c):
    out = []
    for f in faces(c):
        t = norm(f.get("oracle_text", ""), c["name"])
        for line in t.split("\n"):
            line = line.strip().rstrip(".").strip()
            if not line:
                continue
            out.append(("own", line.lower()))
            for q in re.findall(r"\"([^\"]+)\"", line):
                out.append(("granted", q.strip().rstrip(".").lower()))
    return out


def loose(a):
    a = re.sub(r"\{[wubrgcs]\}|\{[wubrg]/[wubrgp]\}", "{M}", a)
    a = re.sub(r"\{\d+\}|\{x\}", "{N}", a)
    a = re.sub(r"\b(white|blue|black|red|green|colorless)\b", "COLOUR", a)
    a = re.sub(r"\b(\d+|one|two|three|four|five|six|seven|x)\b", "N", a)
    a = re.sub(r"\b(creature|artifact|enchantment|land|permanent|planeswalker)s?\b", "TYPE", a)
    return a


def main():
    use_loose = "--loose" in sys.argv
    res_only = "--resource" in sys.argv
    max_rank = 10**9
    if "--max-rank" in sys.argv:
        max_rank = int(sys.argv[sys.argv.index("--max-rank") + 1])
    cards = []
    for line in gzip.open(DATA, "rt"):
        c = json.loads(line)
        if c.get("legalities", {}).get("commander") != "legal":
            continue
        cards.append(c)
    index = collections.defaultdict(set)
    for c in cards:
        for kind, a in abilities(c):
            if len(a) < 12:
                continue  # keywords and other short lines match everything
            index[a].add(c["name"])
            if use_loose:
                index["L:" + loose(a)].add(c["name"])
    rows = []
    for c in cards:
        if not can_be_commander(c):
            continue
        rank = c.get("edhrec_rank") or 10**6
        if rank > max_rank:
            continue
        seen = set()
        for kind, a in abilities(c):
            if len(a) < 12 or (res_only and not RESOURCE.search(a)):
                continue
            keys = [a] + (["L:" + loose(a)] if use_loose else [])
            for k in keys:
                others = sorted(index.get(k, set()) - {c["name"]})
                if others and (k not in seen):
                    seen.add(k)
                    rows.append((rank, c["name"], "".join(c.get("color_identity", [])), kind,
                                 "loose" if k.startswith("L:") else "exact", a, others))
    rows.sort()
    for rank, name, ci, kind, how, a, others in rows:
        more = f" (+{len(others) - 8} more)" if len(others) > 8 else ""
        print(f"#{rank} {name} [{ci}] {kind}/{how}: {a[:110]}\n      = {', '.join(others[:8])}{more}")


if __name__ == "__main__":
    main()
