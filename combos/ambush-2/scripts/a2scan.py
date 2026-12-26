"""Round 8 ambush scan: triggers sparked by someone else's action, with loop-shaped effects.

usage:
  python3 -I a2scan.py attack [--src creature|any] [--eff untap,mana,token,copy,...] [--vcmax N]
      triggered abilities whose trigger clause is an attack that an opponent (or any player) can make:
      "attacks you", "a player attacks", "a creature attacks" (not "you control"), "enchanted player is
      attacked", "an opponent attacks", "defending player"
  python3 -I a2scan.py opp ACTION [...same flags]
      ACTION in cast, draw, dies, upkeep, endstep, enter, land, discard, target, activate
  python3 -I a2scan.py window [--src creature]
      activated abilities usable only on an opponent's turn, during combat, or while attacking or
      blocking (the round 7 "108")

Effects: untap (untap all / untap target / untap N), mana (adds mana), bigmana (3+ mana or scaling),
treasure, token, copy (copies a spell/ability), blink, extra (extra combat/turn), draw, cast.
Each row shows the Spellbook variantCount (0 when absent from the scratchpad's sb_allcards.jsonl),
the colour identity, the cost, the price, and flags: LIMIT (once each turn, first time, during your
turn), MAY (optional), IF (intervening if), PUN (an opponent may pay to stop it).
"""
import re, sys
from pathlib import Path
sys.path.insert(0, __file__.rsplit("/", 3)[0] + "/lib")
from ambush import cards, norm_text, load_counts  # noqa: E402

TRIG = re.compile(r"(?:^|(?<=[.\n] )|\n)(?:[A-Z][\w' ]+ — )?((?:When|Whenever|At)\b[^,]*(?:, if [^,]*)?),\s*([^\n]*)")
ACT = re.compile(r"^(?:[A-Z][\w' ]+ — )?([^:\n\"]{0,80}):\s*([^\n]*)$", re.M)

ATTACK_OTHER = re.compile(
    r"attacks? you\b|attack you\b|attacks? (?:you or|a planeswalker you|one or more planeswalkers you)"
    r"|is attacked|are attacked|a player attacks|an opponent attacks|each player attacks|another player attacks"
    r"|(?:a|one or more|two or more) creatures? (?:attacks?|attack)(?! one of your| an? opponent)"
    r"|creatures? an opponent controls attacks?|creatures? your opponents control attacks?"
    r"|defending player|a creature attacks|one or more creatures attack\b", re.I)
SELF_ATTACK = re.compile(r"you control attacks?|you attack|~ attacks|~ and at least|equipped creature attacks"
                         r"|enchanted creature attacks|creatures you control attack|attacks one of your opponents"
                         r"|attack one of your opponents|attacks an opponent", re.I)

OPP_ACTIONS = {
    "cast": r"(an opponent|a player|each opponent|another player) casts?|opponents? casts?|a spell an opponent",
    "draw": r"(an opponent|a player|each opponent|another player) draws?|opponents? draws?",
    "dies": r"(creature|permanent) an opponent controls (dies|is put)|creature you don't control dies|opponent's creature dies",
    "upkeep": r"beginning of (each opponent's|each player's|each) upkeep|each opponent's upkeep",
    "endstep": r"beginning of (each opponent's|each player's|each) end step|each end step|beginning of the end step",
    "enter": r"enters? (the battlefield )?under an opponent's control|an opponent controls enters|you don't control enters",
    "land": r"opponent plays a land|player plays a land|land enters the battlefield under an opponent",
    "discard": r"opponent discards|player discards",
    "target": r"becomes the target of a spell or ability an opponent controls|spell an opponent controls targets",
    "activate": r"opponent activates|player activates",
    "combat": r"beginning of combat on each (opponent's|player's)|beginning of each combat",
    "tap": r"opponent taps|player taps|becomes tapped",
}

EFF = [
    ("untapall", r"untap (all|each) "),
    ("untap", r"\buntap\b"),
    ("bigmana", r"add (\{[^}]+\}){3,}|add (three|four|five|six|seven|eight|x|that much|an amount)|for each"),
    ("mana", r"\badd \{|\badd (one|two)"),
    ("treasure", r"treasure"),
    ("token", r"\bcreates?\b"),
    ("copy", r"\bcop(y|ies)\b"),
    ("blink", r"exile [^.]*return|flicker"),
    ("extra", r"additional (combat|turn)|extra (combat|turn)"),
    ("draw", r"\bdraws?\b"),
    ("cast", r"you may cast|without paying"),
    ("counter", r"counters? on"),
    ("damage", r"deals? \d+ damage|deals? damage|loses? \d+ life|loses? life"),
]
LIMIT = re.compile(r"only once each turn|this ability triggers only|(first|second|third) (card|spell|time|creature)|once each turn"
                   r"|during your turn|on your turn|for the first time", re.I)
PUN = re.compile(r"unless (that player|they|its controller|that creature's controller)|that player may|they may", re.I)


def arg(name, default=None, cast=str):
    if name in sys.argv:
        return cast(sys.argv[sys.argv.index(name) + 1])
    return default


def effs(e):
    e = e.lower()
    return [n for n, rx in EFF if re.search(rx, e)]


def fmt(c, vc, clause, eff, extra=""):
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
    return (f"[{vc.get(c['name'], 0):>4}] {c['name']} [{''.join(c.get('color_identity', []))} {c.get('mana_cost') or ''} "
            f"${price} {c.get('type_line','').split(' — ')[0]}] {' '.join(flags)} {effs(eff)}{extra}\n        {clause}, {eff[:320]}")


def src_ok(c, src):
    tl = c.get("type_line", "")
    if src == "creature":
        return "Creature" in tl
    return True


def main():
    mode = sys.argv[1]
    vc = load_counts()
    vcmax = arg("--vcmax", 10**9, int)
    src = arg("--src", "any")
    want = set((arg("--eff") or "").split(",")) - {""}
    n = 0
    for c in cards():
        if vc.get(c["name"], 0) > vcmax or not src_ok(c, src):
            continue
        t = norm_text(c)
        if mode in ("attack", "opp"):
            for m in TRIG.finditer(t):
                cl, eff = m.group(1), m.group(2)
                if mode == "attack":
                    if not ATTACK_OTHER.search(cl) or (SELF_ATTACK.search(cl) and not re.search(r"attacks? you\b", cl)):
                        continue
                else:
                    rx = OPP_ACTIONS[sys.argv[2]]
                    if not re.search(rx, cl, re.I):
                        continue
                e = effs(eff)
                if want and not (set(e) & want):
                    continue
                print(fmt(c, vc, cl, eff))
                n += 1
        elif mode == "window":
            for m in ACT.finditer(t):
                cost, eff = m.group(1), m.group(2)
                if not re.search(r"\{|\btap\b|sacrifice|discard|exile|pay", cost, re.I):
                    continue
                if not re.search(r"only during (an opponent's turn|combat|the declare|each opponent)|only if ~ is (attacking|blocking)"
                                 r"|only during an opponent|only while|only during the declare blockers|only during your opponent",
                                 eff, re.I):
                    continue
                e = effs(eff)
                if want and not (set(e) & want):
                    continue
                print(fmt(c, vc, cost, eff))
                n += 1
    print(n, file=sys.stderr)


if __name__ == "__main__":
    main()
