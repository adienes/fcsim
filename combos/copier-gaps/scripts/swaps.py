"""Find copier swaps Spellbook doesn't list.

For each saved Spellbook variant of a copier, find the card whose ability the copier copies (from the
step text), then test every other copier's source restriction and ability kind against that card, and
look for the swapped card set among the saved variants of the other copier.

usage: python3 -I combos/copier-gaps/scripts/swaps.py COMBOS.json [--copier NAME] [--target NAME]
Prints: original id, popularity, copier -> candidate, copied card (types), whether listed, cost note.
Every line still needs reading: the step text is free prose and the parser is loose.
"""
import gzip, json, re, sys

DATA = "data/scryfall/oracle-cards.jsonl.gz"

# name: (short, cost per copy, restriction, kinds, notes)
COPIERS = {
    "Echo, Perceptive Prodigy": ("Echo", "{1}", "creature", "AT", "creature, vigilance, legendary"),
    "Gogo, Master of Mimicry": ("Gogo", "{2}/copy", "any", "AT", "creature, legendary"),
    "Adric, Mathematical Genius": ("Adric", "{2}{U}", "any", "AT", "creature, legendary"),
    "Mister Fantastic": ("Mister Fantastic", "{R}{G}{W}{U} two copies", "any", "T", "creature, vigilance"),
    "Weaver of Harmony": ("Weaver", "{G}", "enchantment", "AT", "enchantment creature"),
    "Abstruse Archaic": ("Abstruse", "{1}", "colorless", "AT", "colourless creature, vigilance"),
    "The Peregrine Dynamo": ("Dynamo", "{1}", "legendary-other-noncommander", "AT", "artifact creature, haste"),
    "Tawnos, Urza's Apprentice": ("Tawnos", "{U}{R}", "artifact", "AT", "creature, haste"),
    "Strionic Resonator": ("Strionic", "{2}", "any", "T", "artifact"),
    "Lithoform Engine": ("Lithoform", "{2}", "any", "AT", "artifact"),
    "Peter Parker's Camera": ("Camera", "{2}, 3 uses", "any", "AT", "artifact"),
}


def load_cards():
    out = {}
    with gzip.open(DATA, "rt") as f:
        for line in f:
            c = json.loads(line)
            out[c["name"]] = c
            for face in c.get("card_faces", []) or []:
                out.setdefault(face.get("name"), c)
    return out


def src_ok(restr, c):
    tl = c.get("type_line", "")
    if restr == "any":
        return True
    if restr == "creature":
        return "Creature" in tl
    if restr == "enchantment":
        return "Enchantment" in tl
    if restr == "artifact":
        return "Artifact" in tl
    if restr == "colorless":
        cols = c.get("colors")
        if cols is None:
            cols = sum((f.get("colors", []) for f in c.get("card_faces", [])), [])
        return not cols
    if restr.startswith("legendary"):
        return "Legendary" in tl
    return False


def short(n):
    return n.split(",")[0].split(" // ")[0]


def copied_cards(v, copier):
    sh = COPIERS[copier][0].lower()
    hits = []
    for s in v["steps"].split("\n"):
        sl = s.lower()
        if sh not in sl or "cop" not in sl:
            continue
        tail = sl.split("copying", 1)[1] if "copying" in sl else sl
        for c in v["cards"]:
            if c == copier:
                continue
            if short(c).lower() in tail or c.lower() in tail:
                hits.append(c)
        if "the creature's trigger" in tail:
            hits.append("(a creature's granted trigger)")
    return list(dict.fromkeys(hits))


def main():
    data = json.load(open(sys.argv[1]))
    only = sys.argv[sys.argv.index("--copier") + 1] if "--copier" in sys.argv else None
    target = sys.argv[sys.argv.index("--target") + 1] if "--target" in sys.argv else None
    cards = load_cards()
    listed = {}
    for cop, vs in data.items():
        for v in vs:
            listed.setdefault(frozenset(v["cards"]), []).append(v["id"])
    seen = set()
    for cop, vs in data.items():
        if cop not in COPIERS or (only and cop != only):
            continue
        for v in sorted(vs, key=lambda v: -(v["pop"] or 0)):
            srcs = copied_cards(v, cop)
            if not srcs:
                continue
            for s in srcs:
                c = cards.get(s, {})
                tl = c.get("type_line", "?")
                for other, (osh, cost, restr, kinds, note) in COPIERS.items():
                    if other == cop or other in v["cards"] or (target and other != target):
                        continue
                    if s.startswith("("):
                        ok = restr in ("any", "creature")
                    else:
                        ok = src_ok(restr, c)
                    if not ok:
                        continue
                    newset = frozenset([x for x in v["cards"] if x != cop] + [other])
                    key = (newset, s)
                    if key in seen:
                        continue
                    seen.add(key)
                    lst = listed.get(newset)
                    print(f"{v['id']} pop{v['pop']} [{v['identity']}] {cop} -> {other} ({cost}) | copies {s} [{tl}]"
                          f" | with {' + '.join(x for x in v['cards'] if x != cop)} | {'LISTED ' + ','.join(lst) if lst else 'unlisted'}")


if __name__ == "__main__":
    main()
