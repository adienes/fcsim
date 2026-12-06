"""Load Commander-legal cards from the local Scryfall data, with face texts joined."""
import gzip, json, os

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
            c["_text"] = text(c)
            out.append(c)
    return out
