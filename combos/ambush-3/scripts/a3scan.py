"""Round 9 ambush scan: mana and damage that come from other players' combats.

usage:
  python3 -I a3scan.py combat [--eff mana,treasure,untap,...] [--side any|self|all] [--vcmax N]
      triggered abilities whose trigger is combat-shaped (attack, block, beginning of combat,
      combat damage, dealt damage), tagged by whose combat sets them off:
        ANY   fires on an opponent's combat too ("a player attacks", "a creature attacks",
              "each combat", "attacks you", "~ blocks", "deals combat damage" with no "to a player",
              "is dealt damage")
        SELF  your combat only ("~ attacks", "you attack", "creatures you control attack",
              "combat damage to a player", "combat on your turn", "becomes blocked")
  python3 -I a3scan.py damage [--vcmax N]
      "is dealt damage" / "dealt damage to you" / "a source deals damage to ~" triggers and statics
      with mana, Treasure, untap or token effects (Raphael-style damage-to-mana)
  python3 -I a3scan.py forcers
      goad, "attacks each combat if able", "attacks ... this turn if able", "must attack", "blocks
      each combat if able", "must be blocked", lure; tagged LASTS when the effect isn't one-shot
  python3 -I a3scan.py act [--eff ...]
      activated abilities usable only in combat, while attacking or blocking, or on an
      opponent's turn, that make mana, untap or copy (extends round 8's `window`)

Rows show the Spellbook variantCount from the scratchpad's sb_allcards.jsonl (0 when absent),
colour identity, mana cost, price, side, flags (LIMIT, MAY, IF, PUN) and effect tags.
"""
import re, sys
from pathlib import Path
sys.path.insert(0, __file__.rsplit("/", 3)[0] + "/lib")
from ambush import cards, norm_text, load_counts  # noqa: E402

TRIG = re.compile(r"(?:^|(?<=[.\n] )|\n)(?:[A-Z][\w' ]+ — )?((?:When|Whenever|At)\b[^,]*(?:, if [^,]*)?),\s*([^\n]*)")
ACT = re.compile(r"^(?:[A-Z][\w' ]+ — )?([^:\n\"]{0,90}):\s*([^\n]*)$", re.M)

COMBAT = re.compile(r"\battack|\bblock|\bcombat\b|dealt damage|deals damage to (?:~|you)\b|is attacked|are attacked", re.I)
SELF = re.compile(
    r"~ attacks(?! or blocks)|~ and at least|you attack|creatures? you control attacks?|creatures you control attack"
    r"|attacks? (?:an|one of your|each) opponents?|equipped creature attacks|enchanted creature attacks"
    r"|combat damage to (?:a|an|that|target|each) (?:player|opponent)|combat damage to one or more players"
    r"|combat on your turn|your combat|during your turn|on your turn|~ becomes blocked|becomes blocked"
    r"|attacking creature you control|you control becomes blocked|whenever you attack", re.I)
ANYSIDE = re.compile(
    r"a player attacks|each player attacks|an opponent attacks|another player attacks|attacks? you\b|is attacked|are attacked"
    r"|(?:^|\W)(?:a|one or more|two or more|another) (?:\w+ )?creatures? (?:attacks?|blocks?)\b"
    r"|creatures? (?:an opponent|your opponents|you don't) controls? (?:attacks?|blocks?)"
    r"|beginning of (?:each|the) combat|beginning of combat on each|each combat|each opponent's combat"
    r"|~ blocks|blocks or becomes blocked|~ attacks or blocks|deals combat damage(?! to (?:a|an|that|target|each|one) (?:player|opponent))"
    r"|is dealt (?:combat )?damage|are dealt damage|dealt damage|deals damage to (?:~|you)\b|a creature blocks"
    r"|blocking creature|defending player", re.I)

EFF = [
    ("untapall", r"untap (all|each) "),
    ("untapland", r"untap (up to \w+ )?(target |those |all |each )?lands?\b|untap [^.]*lands? you control"),
    ("untap", r"\buntap\b"),
    ("bigmana", r"add (\{[^}]+\}){3,}|add (three|four|five|six|seven|eight|x|that much|an amount)|for each|equal to"),
    ("mana", r"\badd \{|\badd (one|two|x|that much|an amount)|\badd [^.]*mana"),
    ("treasure", r"treasure"),
    ("token", r"\bcreates?\b"),
    ("copy", r"\bcop(y|ies)\b"),
    ("extra", r"additional (combat|turn)|extra (combat|turn)"),
    ("damage", r"deals? (\d+|x|that much) damage|deals? damage|loses? (\d+|x|that much) life"),
    ("draw", r"\bdraws?\b"),
]
LIMIT = re.compile(r"only once each turn|this ability triggers only|(first|second|third) (card|spell|time|creature)|once each turn"
                   r"|during your turn|on your turn|for the first time", re.I)
PUN = re.compile(r"unless (that player|they|its controller|that creature's controller)|that player may|they may", re.I)


def arg(name, default=None, cast=str):
    return cast(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else default


def effs(e):
    e = e.lower()
    return [n for n, rx in EFF if re.search(rx, e)]


def side(clause):
    s, a = bool(SELF.search(clause)), bool(ANYSIDE.search(clause))
    if a and not s:
        return "ANY"
    if s and not a:
        return "SELF"
    if a and s:
        return "MIX"
    return "?"


def fmt(c, vc, sd, clause, eff):
    flags = []
    full = clause + ", " + eff
    if LIMIT.search(full):
        flags.append("LIMIT")
    if re.search(r"\byou may\b", eff, re.I):
        flags.append("MAY")
    if ", if " in clause:
        flags.append("IF")
    if PUN.search(eff):
        flags.append("PUN")
    price = (c.get("prices") or {}).get("usd")
    return (f"[{vc.get(c['name'], 0):>4}] {sd:4} {c['name']} [{''.join(c.get('color_identity', []))} "
            f"{c.get('mana_cost') or ''} ${price} {c.get('type_line', '').split(' — ')[0]}] {' '.join(flags)} {effs(eff)}"
            f"\n        {clause}, {eff[:300]}")


def combat(vc, dmg_only=False):
    want = set((arg("--eff") or ("mana,bigmana,treasure,untap,untapall,untapland,copy,extra" if not dmg_only
                                  else "mana,bigmana,treasure,untap,untapall,untapland,token,copy")).split(","))
    want_side = arg("--side", "all")
    vcmax = arg("--vcmax", 10**9, int)
    rows = []
    for c in cards():
        n = vc.get(c["name"], 0)
        if n > vcmax:
            continue
        t = norm_text(c)
        for m in TRIG.finditer(t):
            cl, eff = m.group(1), m.group(2)
            if dmg_only:
                if not re.search(r"dealt damage|deals damage to (~|you)\b|damage is dealt to (~|you)", cl, re.I):
                    continue
            elif not COMBAT.search(cl):
                continue
            sd = side(cl)
            if want_side == "any" and sd not in ("ANY", "MIX", "?"):
                continue
            if want_side == "self" and sd != "SELF":
                continue
            e = set(effs(eff))
            if want and not (e & want):
                continue
            rows.append((sd != "ANY", n, fmt(c, vc, sd, cl, eff)))
        if dmg_only:  # statics such as "If a source would deal damage to ~, ... add"
            for line in t.split("\n"):
                if re.search(r"damage (would be )?dealt to ~|deal damage to ~", line, re.I) and re.search(r"\badd\b|treasure|untap", line, re.I) \
                        and not TRIG.match(line):
                    rows.append((True, n, f"[{n:>4}] STAT {c['name']} [{''.join(c.get('color_identity', []))} {c.get('mana_cost') or ''}]\n        {line[:300]}"))
    for _, _, r in sorted(rows, key=lambda x: (x[0], x[1])):
        print(r)
    print(len(rows), file=sys.stderr)


FORCE = re.compile(
    r"\bgoad|attacks? each combat if able|attack each combat if able|attacks? (?:this turn |each combat )?if able"
    r"|must attack|blocks? each combat if able|blocks? (?:this turn )?if able|must be blocked|able to block ~ do so"
    r"|able to block [^.]* do so|attacks? (?:you|a player) [^.]*if able|can't attack you|attack (?:you|that player) if able", re.I)
ONESHOT = re.compile(r"until (?:end of turn|your next turn)|this turn|this combat", re.I)


def forcers(vc):
    rows = []
    for c in cards():
        t = norm_text(c)
        for line in t.split("\n"):
            if not FORCE.search(line):
                continue
            kind = "GOAD" if re.search(r"\bgoad", line, re.I) else ("BLOCK" if re.search(r"block", line, re.I) and not re.search(r"attack", line, re.I) else "ATK")
            lasts = "ONE" if ONESHOT.search(line) and not re.search(r"each combat|for as long|enchanted|equipped|whenever|at the beginning", line, re.I) else "LASTS?"
            n = vc.get(c["name"], 0)
            price = (c.get("prices") or {}).get("usd")
            rows.append((kind, lasts != "LASTS?", n, f"[{n:>4}] {kind:5} {lasts:6} {c['name']} [{''.join(c.get('color_identity', []))} "
                         f"{c.get('mana_cost') or ''} ${price} {c.get('type_line', '').split(' — ')[0]}]\n        {line[:300]}"))
    for *_, r in sorted(rows, key=lambda x: (x[0], x[1], x[2])):
        print(r)
    print(len(rows), file=sys.stderr)


WINDOW = re.compile(r"only during (an opponent's turn|combat|the declare|each opponent|your opponent)|only if ~ is (attacking|blocking)"
                    r"|only while|only during the declare blockers|only during an opponent|only if it's not your turn"
                    r"|only if ~ (attacked|blocked)|only if you've been attacked|only if (a|one or more) creatures? (is |are )?attacking", re.I)


def act(vc):
    want = set((arg("--eff") or "mana,bigmana,treasure,untap,untapall,untapland,copy,extra").split(","))
    rows = []
    for c in cards():
        n = vc.get(c["name"], 0)
        for m in ACT.finditer(norm_text(c)):
            cost, eff = m.group(1), m.group(2)
            if not re.search(r"\{|\btap\b|sacrifice|discard|exile|pay|remove", cost, re.I):
                continue
            if not WINDOW.search(eff):
                continue
            e = set(effs(eff))
            if want and not (e & want):
                continue
            rows.append((n, fmt(c, vc, "ACT", cost, eff)))
    for _, r in sorted(rows):
        print(r)
    print(len(rows), file=sys.stderr)


def main():
    vc = load_counts()
    mode = sys.argv[1]
    if mode == "combat":
        combat(vc)
    elif mode == "damage":
        combat(vc, dmg_only=True)
    elif mode == "forcers":
        forcers(vc)
    elif mode == "act":
        act(vc)


if __name__ == "__main__":
    main()
