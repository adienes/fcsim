"""Tag every legal commander by the loop resources its own text works in.

A commander is a loop half when its text makes or uses a resource that loops: it untaps, makes
mana in a scaling or repeatable way, blinks, copies, triggers on casts or counters, reduces
costs, or returns itself. Tags are generous on purpose; every candidate gets read.

usage: python3 -I tag_commanders.py [--max-rank N] [--tags untap,mana2,...] [--any] [--text]
  prints one line per commander: rank, name, colour identity, tags (and the text with --text)
"""
import gzip, json, re, sys
from pathlib import Path

DATA = Path(__file__).resolve().parents[3] / "data/scryfall/oracle-cards.jsonl.gz"

TAGS = {
    # untapping: another permanent, self, or all
    "untap": r"\buntap (another|target|up to|all|each|two|it|~|that|enchanted|equipped|this)",
    # Q symbol: an untap cost
    "q": r"\{q\}",
    # mana that scales or repeats: X mana, two or more symbols, mana per something
    "mana2": r"add (\{[^}]+\}){2,}|add x |add (two|three|four|five|x) mana|add an amount|add that much|"
             r"mana equal to|for each .* add|add .* for each",
    "mana": r"\badd \{|\badd one mana|\badd (an additional|one additional)",
    "treasure": r"treasure",
    # granting a mana or untap ability to other things
    "grant": r"(have|has|gains?) \"[^\"]*(\{t\}: add|untap)",
    "blink": r"exile [^.]*\. (then )?return|exile [^.]*, then return|return (it|that card|those cards) to the battlefield",
    "copy": r"\bcop(y|ies) (target|it|that|the|each|this|a)",
    "cast": r"whenever (you|a player) casts?",
    "counter": r"whenever (one or more )?[^.]*counters? (is|are) (put|placed)|proliferate|whenever you put one or more",
    "costless": r"cost(s)? (\{[^}]+\}|x|one|two|\d) less|costs? less to|without paying|reduce",
    "abilcost": r"(activated )?abilities[^.]* cost|abilit(y|ies) costs?",
    "selfret": r"return ~ from your graveyard to the battlefield|return it to the battlefield|return ~ to the battlefield",
    "etb": r"whenever (a|an|another|one or more) [^.]*enters",
    "dies": r"whenever (a|an|another|one or more) [^.]*(dies|die|is put into a graveyard)",
    "sacout": r"sacrifice (a|another) [^:]*:",
    "life": r"whenever you gain life|whenever an opponent loses life|whenever (a|an) [^.]*loses life",
    "tapped": r"becomes tapped|becomes untapped|whenever [^.]* taps? ",
    "extra": r"extra (turn|combat)|additional combat",
}


def can_be_commander(c):
    f = (c.get("card_faces") or [c])[0]
    tl = f.get("type_line", "")
    types = tl.split("—")[0].split()
    text = full_text(c)
    if "can be your commander" in text:
        return True
    if "Legendary" not in types:
        return False
    if "Creature" in types:
        return True
    return bool({"Vehicle", "Spacecraft"} & set(tl.split())) and f.get("power") is not None


def full_text(c):
    if c.get("card_faces"):
        return "\n".join(f.get("oracle_text", "") for f in c["card_faces"])
    return c.get("oracle_text", "")


def norm(text, name):
    t = re.sub(r"\([^)]*\)", "", text)
    for n in sorted({name, *name.split(" // "), *[x.split(",")[0] for x in name.split(" // ")]}, key=len, reverse=True):
        if n:
            t = t.replace(n, "~")
    t = re.sub(r"\bthis (creature|artifact|enchantment|permanent|land|vehicle|spacecraft)\b", "~", t, flags=re.I)
    return t.lower()


def load():
    for line in gzip.open(DATA, "rt"):
        c = json.loads(line)
        if c.get("legalities", {}).get("commander") != "legal" or not can_be_commander(c):
            continue
        t = norm(full_text(c), c["name"])
        tags = [k for k, rx in TAGS.items() if re.search(rx, t)]
        yield c, t, tags


def main():
    args = sys.argv[1:]
    max_rank = int(args[args.index("--max-rank") + 1]) if "--max-rank" in args else 10**9
    want = set(args[args.index("--tags") + 1].split(",")) if "--tags" in args else None
    rows = []
    for c, t, tags in load():
        rank = c.get("edhrec_rank") or 10**6
        if rank > max_rank or not tags:
            continue
        if want and not (want & set(tags)):
            continue
        rows.append((rank, c["name"], "".join(c.get("color_identity", [])), tags, t))
    rows.sort()
    for rank, name, ci, tags, t in rows:
        print(f"#{rank}\t{name}\t[{ci}]\t{','.join(tags)}")
        if "--text" in args:
            print("    " + t.replace("\n", "\n    "))
    print(f"{len(rows)} commanders", file=sys.stderr)


if __name__ == "__main__":
    main()
