"""Shared loader and grep over Commander-legal cards in the local Scryfall data.

usage: python3 cards.py 'REGEX' [--type REGEX] [--layout NAME] [--max-mv N]
Prints name, cost, colour identity, type and full text (all faces) for each card whose text
matches REGEX (case-insensitive). Run from the repo root.
"""
import argparse, gzip, json, re

PATH = "data/scryfall/oracle-cards.jsonl.gz"


def text(c):
    if c.get("card_faces"):
        return " // ".join(f"[{f['name']} {f.get('mana_cost','')} | {f.get('type_line','')}] {f.get('oracle_text','')}"
                           for f in c["card_faces"])
    return c.get("oracle_text", "")


def cards():
    for l in gzip.open(PATH, "rt"):
        c = json.loads(l)
        if c.get("legalities", {}).get("commander") != "legal":
            continue
        if c.get("layout") in ("token", "double_faced_token", "emblem", "art_series"):
            continue
        yield c


def fmt(c):
    ci = "".join(c.get("color_identity", [])) or "C"
    return (f"{c['name']} {c.get('mana_cost','')} [{ci}] mv={c.get('cmc')} ${c.get('prices',{}).get('usd')} "
            f"edh={c.get('edhrec_rank')} rel={c.get('released_at')}\n   {c.get('type_line')}\n   "
            + text(c).replace("\n", " / "))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("regex")
    ap.add_argument("--type")
    ap.add_argument("--layout")
    ap.add_argument("--max-mv", type=float)
    ap.add_argument("--names", action="store_true")
    a = ap.parse_args()
    pat = re.compile(a.regex, re.I | re.S)
    n = 0
    for c in cards():
        if a.layout and c.get("layout") != a.layout:
            continue
        if a.type and not re.search(a.type, c.get("type_line", ""), re.I):
            continue
        if a.max_mv is not None and (c.get("cmc") or 0) > a.max_mv:
            continue
        if pat.search(text(c)):
            n += 1
            print(c["name"] if a.names else fmt(c))
    print(f"# {n} cards")


if __name__ == "__main__":
    main()
