"""Untappers a copier could be paid back by, for the Roku + copier loop (round 8).

usage:
  python3 -I untappers.py [--vcmax N] [--target creature|artifact|enchanted|self|any]
  python3 -I untappers.py --tokens [--maxcost N]
      activated creature-token makers whose cost is only {R} and generic mana (default at most 4),
      with no {T}, {Q}, sacrifice, exile or discard: the fresh creature Aura of Dominion taps

Lists activated abilities whose effect untaps a creature (target creature, target artifact
creature, target artifact, target permanent, enchanted or equipped creature, or the source
itself) and whose cost has no {T} or {Q} symbol and no coloured mana other than {R}. The cost may
include "tap an untapped creature you control". Each row shows the Spellbook variantCount (0 when
absent from the scratchpad's sb_allcards.jsonl), colour identity, mana cost and price.
"""
import re, sys
from pathlib import Path
sys.path.insert(0, __file__.rsplit("/", 3)[0] + "/lib")
from ambush import cards, norm_text, load_counts  # noqa: E402

ACT = re.compile(r"^(?:[A-Z][\w' ]+ — )?([^:\n\"]{0,90}):\s*([^\n]*)$", re.M)
KIND = [
    ("enchanted", r"untap enchanted (creature|permanent|artifact)"),
    ("equipped", r"untap equipped creature|tap or untap equipped creature"),
    ("self", r"untap (~|this (creature|artifact|permanent))"),
    ("artifact", r"untap (another )?target artifact( creature)?\b"),
    ("creature", r"untap (another )?target (creature|permanent)\b|tap or untap (another )?target (creature|permanent)"),
]


def arg(name, default=None, cast=str):
    return cast(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else default


def tokens(vc):
    maxcost = arg("--maxcost", 4, int)
    rows = []
    for c in cards():
        for m in ACT.finditer(norm_text(c)):
            cost, eff = m.group(1), m.group(2)
            if re.search(r"\{T\}|\{Q\}|\{[WUBG]|sacrifice|exile|discard|remove|tap an untapped|return", cost, re.I):
                continue
            if not re.search(r"\{", cost) or not re.search(r"create [^.]*creature token", eff, re.I):
                continue
            if re.search(r"only once|only as a sorcery|only during your turn", eff, re.I):
                continue
            total = sum(int(x) if x.isdigit() else 1 for x in re.findall(r"\{([^}]+)\}", cost))
            if total <= maxcost:
                n = vc.get(c["name"], 0)
                rows.append((n, f"[{n:>4}] {c['name']} [{''.join(c.get('color_identity', []))}] {cost}: {eff[:140]}"))
    for _, r in sorted(rows):
        print(r)
    print(len(rows), file=sys.stderr)
    print("note: exhaust and boast reminder text is stripped; check those rows by hand", file=sys.stderr)


def main():
    vc = load_counts()
    if "--tokens" in sys.argv:
        return tokens(vc)
    vcmax = arg("--vcmax", 10**9, int)
    want = arg("--target", "any")
    rows = []
    for c in cards():
        n = vc.get(c["name"], 0)
        if n > vcmax:
            continue
        for m in ACT.finditer(norm_text(c)):
            cost, eff = m.group(1), m.group(2)
            if re.search(r"\{T\}|\{Q\}|\{[WUBG](/[WUBGP])?\}|\{[WUBG]/[WUBG]\}", cost):
                continue
            if not re.search(r"\{|tap an untapped|pay", cost, re.I):
                continue
            for kind, rx in KIND:
                if re.search(rx, eff, re.I) and (want == "any" or want == kind):
                    price = (c.get("prices") or {}).get("usd")
                    rows.append((n, f"[{n:>4}] {c['name']} [{''.join(c.get('color_identity', []))} "
                                    f"{c.get('mana_cost') or ''} ${price}] {kind}\n        {cost}: {eff[:200]}"))
                    break
    for _, r in sorted(rows):
        print(r)
    print(len(rows), file=sys.stderr)


if __name__ == "__main__":
    main()
