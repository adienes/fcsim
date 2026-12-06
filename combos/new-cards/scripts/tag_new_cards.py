"""Tag Commander-legal cards first printed on or after 2025-12-01 by the combo resources they touch.

Usage: python3 -I tag_new_cards.py <oracle-cards.jsonl.gz> <out.tsv> [--keywords]

Writes one row per new card: score, tags, name, mana cost, type, text (newlines as " / ").
Cards whose only loop-relevant text is a keyword mechanic new this year are dropped; those
mechanics belong to another agent's seed.
"""
import gzip
import json
import re
import sys
from collections import Counter

CUTOFF = "2025-12-01"

# Keyword mechanics new this year (another agent's seed). Matched on keywords and on text words.
NEW_MECHANICS = [
    "prepared", "prepare", "power-up", "empower", "sneak", "blight", "teamwork", "vivid",
    "infusion", "repartee", "seek", "opus", "recruit", "storied", "disappear", "increment",
    "strange new worlds", "beam me up", "battlefront", "face a dilemma", "assimilate", "rulebreaker",
    "federation", "paradigm",
]

TAGS = {
    "mana": r"\badd \{|\badd (one|two|three|x|an amount of|that much)\b[^.]*mana|mana of any|\btreasure\b|\bpowerstone\b|\bgold token|create [^.]*mana",
    "untap": r"\buntap\b",
    "blink": r"exile [^.]*(then )?return [^.]*to the battlefield|return (it|that card|them|those cards) to the battlefield|\bflicker",
    "etb": r"\benters\b|\bentered\b",
    "sac": r"\bsacrific",
    "dies": r"\bdies\b|\bdie\b|put into (a|your) graveyard from the battlefield",
    "cast_trig": r"whenever (you|a player|an opponent) casts?\b|whenever you cast",
    "copy": r"\bcop(y|ies)\b",
    "costred": r"costs? \{?[\dx]\}? less|costs? less|less to (cast|activate)|without paying|reduce[sd]? by",
    "reanimate": r"return [^.]*from (your|a) graveyard to the battlefield|put [^.]*from [^.]*graveyard onto the battlefield",
    "token": r"\bcreate\b",
    "draw": r"\bdraws? (a|one|two|three|x|that many)? ?cards?\b",
    "lifeloss": r"loses? \d+ life|loses? (x|that much) life|each opponent loses",
}

# Text that makes a card more loop-prone than its tag count alone suggests.
BONUS = {
    "scaling": r"for each|twice|double|that many|equal to the number",
    "no_tap_activated": r"^(?![^\n]*\{t\})[^\n]*\{[^}]+\}[^\n]*: ",  # an activated ability without {T}
    "self_trigger": r"whenever [^.]*(untap|enters|dies|sacrific|cast|copy|becomes tapped)",
    "return_now": r"return [^.]*to the battlefield(?! at the beginning)",
    "any_number": r"any number of times|isn't|without paying",
}
PENALTY = {
    "once_turn": r"only once each turn|this ability triggers only once|once each turn|activate only once",
    "sorcery": r"activate only as a sorcery",
}


def card_text(c):
    if "card_faces" in c and not c.get("oracle_text"):
        return "\n".join(f.get("oracle_text", "") for f in c["card_faces"])
    return c.get("oracle_text", "") or ""


def main():
    src, out = sys.argv[1], sys.argv[2]
    show_kw = "--keywords" in sys.argv
    new, old_kw = [], Counter()
    with gzip.open(src, "rt") as f:
        for line in f:
            c = json.loads(line)
            if c.get("legalities", {}).get("commander") != "legal":
                continue
            if c.get("reprint") is False and c.get("released_at", "") >= CUTOFF:
                new.append(c)
            else:
                old_kw.update(c.get("keywords", []))
    if show_kw:
        kw = Counter(k for c in new for k in c.get("keywords", []))
        for k, n in kw.most_common():
            if old_kw[k] <= 3:
                print(f"{n:4d} new / {old_kw[k]:3d} old  {k}")
    rows = []
    for c in new:
        text = card_text(c)
        low = text.lower()
        name = c["name"]
        # strip self-name so "enters" from reminder text etc. is still caught but names are not
        tags = [t for t, rx in TAGS.items() if re.search(rx, low, re.M)]
        kws = [k.lower() for k in c.get("keywords", [])]
        mech = [m for m in NEW_MECHANICS if m in kws or re.search(rf"\b{re.escape(m)}\b", low)]
        loop_tags = [t for t in tags if t not in ("token", "draw", "lifeloss", "etb")]
        if not loop_tags:
            continue
        score = len(loop_tags) + 0.5 * ("etb" in tags)
        bon = [b for b, rx in BONUS.items() if re.search(rx, low, re.M)]
        pen = [p for p, rx in PENALTY.items() if re.search(rx, low, re.M)]
        score += len(bon) - 1.5 * len(pen)
        if mech:
            score -= 2  # mostly another agent's ground
        rows.append((score, ",".join(tags), ",".join(bon), ",".join(pen), ",".join(mech), name,
                     c.get("mana_cost", ""), c.get("type_line", ""), "".join(sorted(c.get("color_identity", []))),
                     c.get("released_at", ""), text.replace("\n", " / ")))
    rows.sort(key=lambda r: -r[0])
    with open(out, "w") as f:
        f.write("score\ttags\tbonus\tpenalty\tnewmech\tname\tcost\ttype\tci\treleased\ttext\n")
        for r in rows:
            f.write("\t".join(str(x) for x in r) + "\n")
    print(f"{len(new)} new commander-legal cards; {len(rows)} tagged with a loop resource", file=sys.stderr)
    print(Counter(t for r in rows for t in r[1].split(",") if t).most_common(), file=sys.stderr)
    print("with new mechanic:", sum(1 for r in rows if r[4]), file=sys.stderr)


if __name__ == "__main__":
    main()
