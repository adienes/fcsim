"""Creature-source abilities whose effect untaps a group that can include Echo, Perceptive Prodigy.

Echo is a legendary blue Human Hero creature with vigilance, mana value 3, power 1. A copy of an ability
that untaps Echo and at least one mana source loops for {1} a pass. Prints creature cards (and Auras or
Equipment granting such an ability to a creature) whose text says "untap all/each ..." with the group.

usage: python3 -I combos/copier-gaps/scripts/echo_untappers.py   (run from the repo root)
"""
import gzip, json, re

DATA = "data/scryfall/oracle-cards.jsonl.gz"
RX = re.compile(r"untap (all|each|up to (?:two|three|four|x)|two|three|x)\b([^.]*)", re.I)


def text_of(c):
    if c.get("oracle_text"):
        return c["oracle_text"]
    return "\n".join(f.get("oracle_text", "") for f in c.get("card_faces", []))


def main():
    rows = []
    with gzip.open(DATA, "rt") as f:
        for line in f:
            c = json.loads(line)
            if c.get("legalities", {}).get("commander") != "legal":
                continue
            tl = c.get("type_line", "")
            t = re.sub(r"\([^)]*\)", "", text_of(c))
            creature = "Creature" in tl
            grants = bool(re.search(r"(enchanted|equipped) creature (gets[^.]*and )?has \"", t, re.I))
            if not (creature or grants):
                continue
            for s in re.split(r"(?<=[.!\"])\s+|\n", t):
                m = RX.search(s)
                if not m:
                    continue
                grp = m.group(0).lower()
                if "land" in grp and "creature" not in grp and "permanent" not in grp:
                    continue
                if "opponent" in grp or "they control" in grp:
                    continue
                rows.append((c.get("edhrec_rank") or 99999, c["name"], c.get("mana_cost", ""), "".join(c.get("color_identity", [])), s.strip()[:220]))
    for r in sorted(rows):
        print(f"{r[1]} | {r[2]} | {r[3]} | {r[4]}")


if __name__ == "__main__":
    main()
