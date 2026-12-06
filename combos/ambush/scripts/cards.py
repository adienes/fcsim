"""Load Commander-legal cards from the local Scryfall data, with face texts joined."""
import gzip, json, os, re

DATA = os.path.join(os.path.dirname(__file__), "..", "..", "..", "data", "scryfall", "oracle-cards.jsonl.gz")


def text(c):
    if c.get("oracle_text"):
        return c["oracle_text"]
    return "\n//\n".join(f.get("oracle_text", "") for f in c.get("card_faces", []))


def load():
    out = []
    with gzip.open(DATA, "rt") as f:
        for line in f:
            c = json.loads(line)
            if c.get("legalities", {}).get("commander") != "legal":
                continue
            if c.get("layout") in ("token", "art_series", "emblem", "double_faced_token"):
                continue
            t = text(c)
            # replace the card's own name with CARDNAME so regexes don't trip on names
            for nm in c["name"].split(" // "):
                if nm:
                    t = t.replace(nm, "CARDNAME")
            c["_text"] = t
            out.append(c)
    return out


def abilities(t):
    """Split oracle text into abilities (lines), dropping reminder text."""
    t = re.sub(r"\([^)]*\)", "", t)
    return [a.strip() for a in t.split("\n") if a.strip() and a.strip() != "//"]


if __name__ == "__main__":
    import sys
    rx = re.compile(sys.argv[1], re.I)
    for c in load():
        if rx.search(c["_text"]):
            print(f"{c['name']} [{''.join(c.get('color_identity', []))}] {c.get('mana_cost','')} "
                  f"edh={c.get('edhrec_rank')} ${c.get('prices',{}).get('usd')}")
            if "-v" in sys.argv:
                print("   ", c["_text"].replace("\n", " | ")[:600])
