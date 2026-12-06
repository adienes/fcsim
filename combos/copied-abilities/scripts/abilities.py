"""Split every Commander-legal card into its activated and triggered abilities, and tag them.

usage: python3 abilities.py [--kind act|trig] [--src creature|artifact|enchantment|legendary|colorless|land|planeswalker]
                            [--eff REGEX] [--cost REGEX] [--notap] [--nomana] [--max-mana N] [--since DATE] [--count]
Each row: kind, source tags, card name, mana cost, cost (for activated), the ability text.
--eff filters on the ability's effect text, --cost on its cost text. --max-mana N keeps activated
abilities whose generic+coloured mana in cost is at most N (X counts as 0).
Run from the repo root.
"""
import gzip
import json
import re
import sys

DATA = "data/scryfall/oracle-cards.jsonl.gz"
TRIG = re.compile(r"^(?:[A-Z][^—\n]{0,40} — )?(When|Whenever|At)\b", re.I)
ACT = re.compile(r"^(?:[A-Z][^—\n]{0,40} — )?([^:\"\n]{1,160}?):\s+(.+)$")
COSTY = re.compile(r"\{|tap |sacrifice|discard|pay |remove|exile|untap|return|reveal|collect|put|blight|forage|exert|\[", re.I)


def faces(c):
    if c.get("card_faces") and not c.get("oracle_text"):
        return [(f.get("type_line", ""), f.get("oracle_text", ""), f.get("mana_cost", "")) for f in c["card_faces"]]
    return [(c.get("type_line", ""), c.get("oracle_text", ""), c.get("mana_cost", ""))]


def src_tags(type_line, c):
    tl = type_line.lower()
    tags = [t for t in ("creature", "artifact", "enchantment", "land", "planeswalker", "battle", "instant", "sorcery") if t in tl]
    if "legendary" in tl:
        tags.append("legendary")
    if not c.get("colors") and "land" not in tl:
        tags.append("colorless")
    return tags


def mana_in(cost):
    n = 0
    for sym in re.findall(r"\{([^}]+)\}", cost):
        if sym.isdigit():
            n += int(sym)
        elif sym in ("T", "Q", "X", "E"):
            continue
        else:
            n += 1
    return n


def abilities(c):
    for tl, text, mc in faces(c):
        text = re.sub(r"\([^)]*\)", "", text)
        for line in text.split("\n"):
            line = line.strip()
            if not line:
                continue
            if TRIG.match(line):
                yield "trig", tl, "", line
                continue
            m = ACT.match(line)
            if m and COSTY.search(m.group(1)) and not m.group(1).lower().startswith(("as long as", "if ", "each ", "you may")):
                yield "act", tl, m.group(1), m.group(2)


def main():
    a = sys.argv[1:]

    def opt(name, default=None):
        if name in a:
            v = a[a.index(name) + 1]
            return v
        return default
    kind, src = opt("--kind"), opt("--src")
    eff = re.compile(opt("--eff"), re.I) if opt("--eff") else None
    costrx = re.compile(opt("--cost"), re.I) if opt("--cost") else None
    maxm = int(opt("--max-mana")) if opt("--max-mana") else None
    since = opt("--since")
    notap, nomana, count = "--notap" in a, "--nomana" in a, "--count" in a
    n = 0
    with gzip.open(DATA, "rt") as f:
        for line in f:
            c = json.loads(line)
            if c.get("legalities", {}).get("commander") != "legal":
                continue
            if since and (c.get("reprint") or c.get("released_at", "") < since):
                continue
            for k, tl, cost, body in abilities(c):
                if kind and k != kind:
                    continue
                tags = src_tags(tl, c)
                if src and src not in tags:
                    continue
                if eff and not eff.search(body):
                    continue
                if costrx and not costrx.search(cost):
                    continue
                if notap and ("{T}" in cost or "{Q}" in cost):
                    continue
                if nomana and re.search(r"\{[0-9WUBRGCX]", cost):
                    continue
                if maxm is not None and k == "act" and mana_in(cost) > maxm:
                    continue
                n += 1
                if not count:
                    pr = c.get("prices", {}).get("usd")
                    print(f"[{k}] {'/'.join(tags)} | {c['name']} {c.get('mana_cost','')} ${pr} edh{c.get('edhrec_rank')} {c.get('released_at','')[:4]} || {cost + ': ' if cost else ''}{body[:260]}")
    if count:
        print(n)


if __name__ == "__main__":
    main()
