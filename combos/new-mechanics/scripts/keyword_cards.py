"""Dump Commander-legal cards carrying given keywords, compactly, for reading.

usage: python3 keyword_cards.py Opus Increment ...   (no args: counts of recent-only keywords)
"""
import gzip, json, sys, collections

PATH = "data/scryfall/oracle-cards.jsonl.gz"


def text(c):
    if "card_faces" in c and not c.get("oracle_text"):
        return " // ".join(f"{f['name']} {f.get('mana_cost','')}: {f.get('oracle_text','')}" for f in c["card_faces"])
    return c.get("oracle_text", "")


def cards():
    for l in gzip.open(PATH, "rt"):
        c = json.loads(l)
        if c.get("legalities", {}).get("commander") != "legal":
            continue
        yield c


def main():
    want = set(a.lower() for a in sys.argv[1:])
    if not want:
        first = {}
        cnt = collections.Counter()
        for c in cards():
            for k in c.get("keywords", []):
                cnt[k] += 1
                d = c["released_at"]
                first[k] = min(first.get(k, d), d)
        for k, n in cnt.most_common():
            if first[k] >= "2025-11-01":
                print(n, k, first[k])
        return
    for c in cards():
        kws = [k.lower() for k in c.get("keywords", [])]
        if want & set(kws):
            pt = f" {c.get('power','')}/{c.get('toughness','')}" if "power" in c else ""
            print(f"## {c['name']} {c.get('mana_cost','')} [{c['type_line']}]{pt} id={''.join(c['color_identity'])} {c['released_at']} edh={c.get('edhrec_rank')}")
            print("   " + text(c).replace("\n", " | "))


if __name__ == "__main__":
    main()
