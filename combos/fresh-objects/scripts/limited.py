"""Abilities held back only by a per-object limit, tagged by limit and by effect.

usage: python3 -I limited.py [--limit KIND[,KIND]] [--effect KIND[,KIND]] [--type REGEX] [--ci WUBRG]
                             [--maxmana N] [--counts] [--max N]

Limits (on the ability's own line):
  once_turn   "Activate only once each turn" / "only once each turn" on an activated ability
  once_ever   "Activate only once" (no "each turn"), exhaust, power-up
  trig_once   "This ability triggers only once each turn"
  first_time  "for the first time each turn" / "the first time ... each turn" (read: some track the player)
  loyalty     a loyalty ability (once per turn per planeswalker, CR 606.3)
  tap_noncre  a {T} ability on a noncreature permanent (a fresh one is untapped and can tap at once)
Effects: untap, mana, copy, combat, turn, token, tokcopy, draw, blink, counter, damage, cast.
--counts prints a limit x effect table instead of the cards. Sorted by EDHREC rank.
"""
import argparse, collections, os, re, sys
sys.path.insert(0, __file__.rsplit("/", 3)[0] + "/lib")
from cards import load_as_printed as load

EFFECTS = {
    "untap": r"\buntap\b",
    "mana": r"\badd \{|\badd (one|two|three|x) mana|mana of any",
    "copy": r"\bcopy (target|it|that)|copies of|copy of (target|that) (activated|triggered|spell)",
    "combat": r"additional combat",
    "turn": r"extra turn|additional (beginning|upkeep|main|end) ",
    "token": r"\bcreate\b",
    "tokcopy": r"token that's a copy|tokens that are copies",
    "draw": r"\bdraws? (a|two|three|x|that many|cards?)\b",
    "blink": r"\bexile\b[^.]*\breturn (it|that card|them|those cards) to the battlefield",
    "counter": r"put (a|an|one|two|three|x) [^.]*counters? on",
    "damage": r"deals? [^.]*damage",
    "cast": r"\bcast\b[^.]*without paying",
}
LIMITS = {
    "once_turn": r"only once each turn|activate (?:this ability |these abilities )?only once each turn",
    "once_ever": r"activate (?:this ability |each exhaust ability )?only once\b(?! each)|\bexhaust\b|power-up",
    "trig_once": r"triggers? only once each turn",
    "first_time": r"first time each turn|for the first time\b[^.]*each turn|the first [a-z ]+ each turn",
}
NONCRE = re.compile(r"\b(Artifact|Enchantment|Land|Planeswalker|Battle)\b")

ap = argparse.ArgumentParser()
ap.add_argument("--limit")
ap.add_argument("--effect")
ap.add_argument("--type")
ap.add_argument("--ci")
ap.add_argument("--maxmana", type=int)
ap.add_argument("--counts", action="store_true")
ap.add_argument("--max", type=int, default=400)
a = ap.parse_args()
want_l = set(a.limit.split(",")) if a.limit else None
want_e = set(a.effect.split(",")) if a.effect else None
typ = re.compile(a.type, re.I) if a.type else None
allowed = None if a.ci is None else set(a.ci.upper().replace("C", ""))


def mana(cost):
    n = 0
    for s in re.findall(r"\{([^}]+)\}", cost):
        if s.isdigit():
            n += int(s)
        elif s in "WUBRGC" or "/" in s:
            n += 1
    return n


def abilities(c):
    """Yield (face_type_line, line) for each ability line."""
    faces = c.get("card_faces") or [c]
    for f in faces:
        tl = f.get("type_line") or c.get("type_line", "")
        txt = re.sub(r"\([^)]*\)", "", f.get("oracle_text") or "")
        for line in txt.split("\n"):
            if line.strip():
                yield tl, line.strip()


rows, table = [], collections.Counter()
for c in sorted(load(), key=lambda c: c.get("edhrec_rank") or 99999):
    if allowed is not None and not set(c["color_identity"]) <= allowed:
        continue
    if typ and not typ.search(c.get("type_line", "")):
        continue
    for tl, line in abilities(c):
        low = line.lower()
        lims = [k for k, rx in LIMITS.items() if re.search(rx, low)]
        m = re.match(r"^([^\"]{0,120}?):\s(.+)$", line)
        is_act = bool(m) and not low.startswith(("whenever", "when ", "at the", "as ", "if "))
        cost = m.group(1) if is_act else ""
        if is_act and re.match(r"^[+−\-−]?\d+$|^\[[+−\-−]?[\dX]+\]$|^[+−\-]X$", cost.strip()):
            lims.append("loyalty")
        if is_act and "{T}" in cost and "Creature" not in tl and NONCRE.search(tl):
            lims.append("tap_noncre")
        if not lims:
            continue
        effs = [k for k, rx in EFFECTS.items() if re.search(rx, low)]
        if want_l and not (want_l & set(lims)):
            continue
        if want_e and not (want_e & set(effs)):
            continue
        if a.maxmana is not None and mana(cost) > a.maxmana:
            continue
        for l in lims:
            for e in effs or ["other"]:
                table[(l, e)] += 1
        rows.append((c, lims, effs, line))

if a.counts:
    ls = list(LIMITS) + ["loyalty", "tap_noncre"]
    es = list(EFFECTS) + ["other"]
    print("limit".ljust(11) + "".join(e[:7].rjust(8) for e in es))
    for l in ls:
        print(l.ljust(11) + "".join(str(table[(l, e)]).rjust(8) for e in es))
    print(f"{len(rows)} ability lines, {len({r[0]['name'] for r in rows})} cards")
else:
    for c, lims, effs, line in rows[: a.max]:
        print(f"{c.get('edhrec_rank') or 99999:>6} {c['name']} [{''.join(c['color_identity']) or 'C'}] "
              f"{c.get('type_line','')[:40]} ${c.get('prices',{}).get('usd')} <{','.join(lims)}|{','.join(effs)}> :: {line[:260]}")
    print(f"-- {len(rows)} lines", file=sys.stderr)
