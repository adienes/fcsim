"""Every untap effect keyed on counters (round 9 seed).

Tags each Commander-legal card's sentences that both untap and mention a counter, so that the
counter is a condition on what gets untapped ("untap each permanent you control with a counter on
it", "untap target creature with a +1/+1 counter", "with N or more counters"), not a cost or an
unrelated clause. Prints one line per sentence, with a form tag:

  ALL      untap each/all ... with a/an/one or more ... counter(s)
  TARGET   untap (up to N) target ... with/that has a ... counter
  OTHER    any other sentence with "untap" and "counter" (read by hand; cost, reminder, etc.)

usage: python3 -I combos/counter-untaps/scripts/counter_untaps.py [--all]   (run from the repo root)
       --all also prints OTHER rows.
"""
import gzip, json, re, sys

DATA = "data/scryfall/oracle-cards.jsonl.gz"
KEYED = re.compile(r"\buntaps?\b[^.]*\b(with|that has|that have|has|have)\b[^.]*\bcounters?\b", re.I)
ALL = re.compile(r"\buntap (all|each|every|those)\b", re.I)
TARGET = re.compile(r"\buntap (up to \w+ )?(other )?target", re.I)


def faces(c):
    if c.get("card_faces") and not c.get("oracle_text"):
        return [(f.get("name"), f.get("type_line", ""), f.get("oracle_text", "")) for f in c["card_faces"]]
    return [(c["name"], c.get("type_line", ""), c.get("oracle_text", ""))]


def main():
    show_all = "--all" in sys.argv
    rows = []
    with gzip.open(DATA, "rt") as f:
        for line in f:
            c = json.loads(line)
            if c.get("legalities", {}).get("commander") != "legal":
                continue
            for fname, tl, txt in faces(c):
                t = re.sub(r"\([^)]*\)", "", txt or "")
                for s in re.split(r"(?<=[.!])\s+|\n", t):
                    low = s.lower()
                    if "untap" not in low or "counter" not in low:
                        continue
                    if KEYED.search(s):
                        form = "ALL" if ALL.search(s) else ("TARGET" if TARGET.search(s) else "KEYED")
                    else:
                        form = "OTHER"
                    if form == "OTHER" and not show_all:
                        continue
                    rows.append((form, c.get("edhrec_rank") or 99999, c["name"], c.get("mana_cost", "") or "",
                                 "".join(c.get("color_identity", [])), tl, s.strip()[:260]))
    order = {"ALL": 0, "KEYED": 1, "TARGET": 2, "OTHER": 3}
    for r in sorted(rows, key=lambda r: (order[r[0]], r[1])):
        print(f"{r[0]:6} | {r[2]} | {r[3]} | {r[4]} | {r[5]} | {r[6]}")
    print(f"# {len(rows)} sentences, {len({r[2] for r in rows})} cards", file=sys.stderr)


if __name__ == "__main__":
    main()
