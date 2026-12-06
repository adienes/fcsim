"""Count, per colour identity, the Commander-legal cards that produce each loop resource.

usage: python3 pie_counts.py                 # table: identity x effect
       python3 pie_counts.py w untap_perm    # list the cards of one cell (exact identity)

The point is to tell a gap that nobody filled from a gap the colour pie leaves open. Tags are
generous regexes over oracle text; read the cards before trusting a cell.
"""
import gzip, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
DATA = os.path.join(ROOT, "data", "scryfall", "oracle-cards.jsonl.gz")

EFFECTS = {
    # non-land permanents or spells that add coloured mana (repeatable or on an event)
    "coloured_mana": r"add (\{[wubrg]\}|one mana of any|mana of any|that much mana of any|[a-z]+ mana in any combination)",
    "untap_land": r"untap (all|up to \w+|target|x target|those|each) (\w+ )?lands?",
    "untap_perm": r"untap (target|another target|each|all|up to \w+ target) (\w+ )?(permanent|creature|artifact|nonland)",
    "mana_on_cast": r"whenever you cast .{0,80}add \{",
    "draw_trigger": r"whenever .{0,120}(you|you may) draws? (a|that many|x|two) cards?",
    "drain_each_opp": r"(each opponent loses|deals? \d+ damage to each opponent|each opponent .{0,20}loses \d+ life)",
    "token_creature": r"create (a|an|one|two|three|x|that many) .{0,60}creature tokens?",
    "token_copy": r"create .{0,40}token (that's a )?cop(y|ies) of",
    "blink": r"exile .{0,60}(then )?return (it|that card|those cards|them) to the battlefield",
    "self_bounce": r"return (this creature|~|it) to (its owner's|your) hand",
    "cost_reduce": r"(spells?|abilities) .{0,60}cost \{\d\} less",
}


def load():
    out = []
    with gzip.open(DATA, "rt") as f:
        for line in f:
            c = json.loads(line)
            if c.get("legalities", {}).get("commander") != "legal":
                continue
            text = c.get("oracle_text") or " // ".join(x.get("oracle_text", "") for x in c.get("card_faces", []))
            if "Land" in c.get("type_line", "") and "//" not in c.get("type_line", ""):
                continue
            out.append((c["name"], "".join(sorted(c.get("color_identity", []))).lower() or "c",
                        text.lower().replace(c["name"].lower(), "~"), c.get("edhrec_rank") or 99999))
    return out


def main():
    cards = load()
    idents = ["c", "w", "u", "b", "r", "g"]
    if len(sys.argv) > 2:
        ident, eff = sys.argv[1], sys.argv[2]
        rx = re.compile(EFFECTS[eff])
        hits = sorted((r, n, t) for n, i, t, r in cards if i == "".join(sorted(ident)) and rx.search(t))
        for r, n, t in hits:
            print(f"{n} (#{r}): {t[:300]}")
        print(len(hits))
        return
    print("effect".ljust(16) + "".join(i.upper().rjust(6) for i in idents))
    for eff, pat in EFFECTS.items():
        rx = re.compile(pat)
        row = [sum(1 for n, i, t, r in cards if i == ident and rx.search(t)) for ident in idents]
        print(eff.ljust(16) + "".join(str(x).rjust(6) for x in row))


if __name__ == "__main__":
    main()
