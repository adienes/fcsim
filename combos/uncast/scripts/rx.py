"""Regex search over Commander-legal card text, with Spellbook variant counts and print dates.

usage: python3 -I rx.py REGEX [--not REGEX] [--since YYYY-MM-DD] [--vcmax N] [--ci WUBRG]
                       [--type REGEX] [--full] [--limit N]

The text is every face's oracle text joined by " // ", the card's own name replaced by ~ and
reminder text dropped. --ci keeps cards whose colour identity is within the given colours.
Counts come from sb_allcards.py's output (missing = below that run's floor, printed as 0).
"""
import gzip, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data/scryfall/oracle-cards.jsonl.gz"
COUNTS = Path("/private/tmp/claude-501/s/956531501500/scratchpad/sb_allcards.jsonl")


def arg(name, default=None, cast=str):
    if name in sys.argv:
        return cast(sys.argv[sys.argv.index(name) + 1])
    return default


def text(c):
    fs = c.get("card_faces") or [c]
    t = " // ".join(f.get("oracle_text", "") for f in fs)
    t = re.sub(r"\([^)]*\)", "", t)
    for n in sorted({c["name"], *c["name"].split(" // "), c["name"].split(",")[0]}, key=len, reverse=True):
        if len(n) > 2:
            t = t.replace(n, "~")
    t = re.sub(r"\bthis (creature|artifact|enchantment|permanent|land|card|vehicle|spacecraft|equipment|aura|saga|class|room)\b",
               "~", t, flags=re.I)
    return t


def main():
    pat = re.compile(sys.argv[1], re.I | re.S)
    neg = arg("--not")
    neg = re.compile(neg, re.I | re.S) if neg else None
    since = arg("--since", "")
    vcmax = arg("--vcmax", 10**9, int)
    ci = arg("--ci")
    typ = arg("--type")
    full = "--full" in sys.argv
    limit = arg("--limit", 10**9, int)
    vc = {}
    if COUNTS.exists():
        for line in COUNTS.open():
            d = json.loads(line)
            vc[d["name"]] = d["variantCount"]
    rows = []
    for line in gzip.open(DATA, "rt"):
        c = json.loads(line)
        if c.get("legalities", {}).get("commander") != "legal":
            continue
        if c.get("layout") in ("token", "art_series", "emblem", "double_faced_token"):
            continue
        if since and (c.get("released_at", "") < since or c.get("reprint")):
            continue
        if ci is not None and not set(c.get("color_identity", [])) <= set(ci.upper()):
            continue
        tl = c.get("type_line", "")
        if typ and not re.search(typ, tl, re.I):
            continue
        t = text(c)
        m = pat.search(t)
        if not m or (neg and neg.search(t)):
            continue
        n = vc.get(c["name"], vc.get(c["name"].split(" // ")[0], 0))
        if n > vcmax:
            continue
        s = t if full else t[max(0, m.start() - 160):m.end() + 120]
        rows.append((c.get("edhrec_rank") or 99999, c, n, s))
    rows.sort(key=lambda r: r[0])
    for rank, c, n, s in rows[:limit]:
        gc = " GC" if c.get("game_changer") else ""
        price = (c.get("prices") or {}).get("usd")
        print(f"{rank:>6} {c['name']} [{''.join(c.get('color_identity', []))} {c.get('mana_cost', '')} "
              f"{c.get('released_at', '')[:7]} vc={n} ${price}{gc}] {tl_short(c)} :: {s.replace(chr(10), ' / ')}")
    print(f"({len(rows)} cards)")


def tl_short(c):
    return (c.get("type_line") or "").replace("Legendary ", "L.")


if __name__ == "__main__":
    main()
