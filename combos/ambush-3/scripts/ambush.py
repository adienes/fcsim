"""Collect triggers that fire on an opponent's action (the ambush seed, round 7).

usage:
  python3 -I ambush.py counts                      table: action x effect, opponent-only triggers
  python3 -I ambush.py list ACTION [EFFECT ...] [--any] [--nolimit] [--vcmax N] [--ci WUBRG]
      the triggers on ACTION (cast, attack, draw, land, activate, enter, dies, gain, lose, discard,
      sac, search, tap, untap, step, target, damage, block, token, mill, cycle, counter, other),
      optionally only those whose effect is one of EFFECT (untap, copy-spell, copy-token, token,
      mana, treasure, blink, return-bf, extra-combat, counter, draw, haste, cast, goad, steal)
  python3 -I ambush.py loopy [--vcmax N]           every opponent-only trigger with a loop-shaped
                                                   effect and no turn limit, grouped by action

Who acts: OPP when the trigger clause names an opponent ("an opponent casts", "a creature an
opponent controls", "attacks you", "you don't control", "each opponent's upkeep", "enchanted player"
on a Curse); ANY when it says "a player", "each player" or an unqualified creature or spell (these
fire on your own actions too, so a self version exists by construction). Spellbook counts come from
the scratchpad's sb_allcards.jsonl (missing cards have 0).
"""
import collections, gzip, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data/scryfall/oracle-cards.jsonl.gz"
COUNTS = Path("/private/tmp/claude-501/s/956531501500/scratchpad/sb_allcards.jsonl")

ACTIONS = [
    ("attack", r"\battacks? you\b|attacks? (?:you or|a planeswalker you|one of your|your)|is attacked|\battacks?\b|attacking"),
    ("block", r"\bblocks?\b"),
    ("cast", r"\bcasts?\b"),
    ("draw", r"\bdraws?\b"),
    ("land", r"plays? a land|land enters|lands? enters?"),
    ("activate", r"activates?"),
    ("enter", r"\benters?\b"),
    ("dies", r"\bdies\b|\bdie\b|put into [^,]*graveyard from the battlefield"),
    ("gain", r"gains? life"),
    ("lose", r"loses? life|loses? \d+ or more life|loses the game"),
    ("discard", r"discards?"),
    ("sac", r"sacrifices?"),
    ("search", r"search(?:es)?"),
    ("tap", r"becomes? tapped|taps?\b"),
    ("untap", r"untaps?|becomes? untapped"),
    ("target", r"becomes? the target"),
    ("damage", r"deals? (?:combat )?damage|dealt damage"),
    ("token", r"creates?|tokens?"),
    ("mill", r"\bmills?\b|from [^,]*library"),
    ("cycle", r"cycles?"),
    ("counter", r"counters? (?:is|are) (?:put|placed)|countered"),
    ("step", r"beginning of|end step|upkeep|draw step|each combat|combat on"),
]

EFFECTS = [
    ("untap", r"\buntap (target|another|up to|all|each|~|it|that|two|three|x|those|enchanted|equipped|one|any)|\buntap them"),
    ("copy-token", r"token that's a copy|tokens that are copies|copy of (target|another|that|it|~|enchanted)"),
    ("copy-spell", r"copy (that|target|it|this|the)( [a-z]+)? (spell|ability)|copy it\b|copy that|copies (it|that)"),
    ("blink", r"exile [^.]*\. (then )?return (it|that card|those cards|the exiled card)|exile [^.]*, then return"),
    ("return-bf", r"return [^.]*to the battlefield|put [^.]*onto the battlefield"),
    ("mana", r"\badd \{|\badd (one|two|three|x|an amount|that much)|\badd [^.]*mana"),
    ("treasure", r"treasure"),
    ("token", r"\bcreates?\b"),
    ("counter", r"put (a|an|one|two|x|that many|n) [^.]*counters? on"),
    ("draw", r"\bdraws? (a|two|three|x|that many|cards?)"),
    ("extra-combat", r"additional (combat|turn)|extra (combat|turn)"),
    ("haste", r"gains? haste"),
    ("cast", r"you may (cast|play)|cast (it|that card|a copy)|without paying"),
    ("goad", r"\bgoad"),
    ("steal", r"gain control|under your control"),
]
LOOPY = {"untap", "copy-token", "copy-spell", "blink", "return-bf", "mana", "treasure", "token",
         "extra-combat", "cast", "goad", "steal"}

LIMIT = (r"only once each turn|this ability triggers only|(first|second|third) (card|spell|time|creature|land)"
         r"|once each turn|each turn,|during your turn|on your turn|during each of your turns|for the first time")
PUNISH = r"may pay|unless (that player|they|he or she|its controller)|that player may|they may"

OPP = (r"opponent|you don't control|other players?|each other player|attacks? you\b|attacks? (you or|a planeswalker you"
       r"|one or more planeswalkers you|your)|is attacked|enchanted player|defending player is you|not you")
ANY = r"\ba player\b|any player|each player|\ba spell\b|a creature (dies|enters|attacks)|another creature|a permanent"
SELF = r"you control|you cast|you draw|you gain|you lose|your graveyard|under your control|you attack|you sacrifice|you activate"

ABILITY_WORD = r"(?:[A-Z][\w' ]+ — )?"
TRIG_START = re.compile(r"(?:^|(?<=[.\n] )|\n)" + ABILITY_WORD + r"((?:When|Whenever|At)\b[^,]*(?:, if [^,]*)?),\s*([^\n]*)")


def faces(c):
    return c.get("card_faces") or [c]


def norm_text(c):
    out = []
    for f in faces(c):
        t = f.get("oracle_text", "") or ""
        t = re.sub(r"\([^)]*\)", "", t)
        names = {c["name"], f.get("name", ""), *c["name"].split(" // ")}
        names |= {n.split(",")[0] for n in list(names)}
        for n in sorted(names, key=len, reverse=True):
            if n and len(n) > 2:
                t = t.replace(n, "~")
        t = re.sub(r"\bthis (creature|artifact|enchantment|permanent|land|card|vehicle|spacecraft|equipment|aura|saga|class|room|spell)\b",
                   "~", t, flags=re.I)
        out.append(t)
    return "\n".join(out)


def who(clause, c):
    cl = clause.lower()
    if re.search(OPP, cl):
        if "enchanted player" in cl and "Curse" not in c.get("type_line", ""):
            return None
        return "OPP"
    if re.search(ANY, cl) and not re.search(SELF, cl):
        return "ANY"
    return None


def action(clause):
    cl = clause.lower()
    for name, rx in ACTIONS:
        if re.search(rx, cl):
            return name
    return "other"


def effects(eff):
    e = eff.lower()
    return {name for name, rx in EFFECTS if re.search(rx, e)}


def load_counts():
    vc = {}
    if COUNTS.exists():
        for line in COUNTS.open():
            d = json.loads(line)
            vc[d["name"]] = d["variantCount"]
            vc[d["name"].split(" // ")[0]] = d["variantCount"]
    return vc


def cards():
    for line in gzip.open(DATA, "rt"):
        c = json.loads(line)
        if c.get("legalities", {}).get("commander") != "legal":
            continue
        if c.get("layout") in ("token", "art_series", "emblem", "double_faced_token"):
            continue
        yield c


def triggers():
    for c in cards():
        t = norm_text(c)
        for m in TRIG_START.finditer(t):
            clause, eff = m.group(1), m.group(2)
            w = who(clause, c)
            if not w:
                continue
            full = clause + ", " + eff
            yield dict(card=c, clause=clause, eff=eff, who=w, act=action(clause), effs=effects(eff),
                       limit=bool(re.search(LIMIT, full.lower())), pun=bool(re.search(PUNISH, eff.lower())))


def arg(name, default=None, cast=str):
    if name in sys.argv:
        return cast(sys.argv[sys.argv.index(name) + 1])
    return default


def row(t, vc):
    c = t["card"]
    price = (c.get("prices") or {}).get("usd")
    cost = c.get("mana_cost") or faces(c)[0].get("mana_cost")
    flags = ("LIMIT " if t["limit"] else "") + ("PUN " if t["pun"] else "")
    return (f"[{vc.get(c['name'], 0):>4}] {c['name']} [{''.join(c.get('color_identity', []))} {cost} ${price}] "
            f"{t['who']} {flags}{sorted(t['effs'])}\n        {t['clause']}, {t['eff'][:300]}")


def main():
    mode = sys.argv[1]
    vc = load_counts()
    vcmax = arg("--vcmax", 10**9, int)
    ci = arg("--ci")
    T = [t for t in triggers() if vc.get(t["card"]["name"], 0) <= vcmax
         and (not ci or set(t["card"].get("color_identity", [])) <= set(ci.upper()))]
    if mode == "counts":
        m = collections.defaultdict(collections.Counter)
        tot = collections.Counter()
        for t in T:
            if t["who"] != "OPP":
                continue
            tot[t["act"]] += 1
            for e in t["effs"] or {"(none)"}:
                m[t["act"]][e] += 1
        effs = [e for e, _ in EFFECTS] + ["(none)"]
        print("action".ljust(10) + "all".rjust(6) + "".join(e[:7].rjust(8) for e in effs))
        for a in sorted(tot, key=lambda k: -tot[k]):
            print(a.ljust(10) + str(tot[a]).rjust(6) + "".join(str(m[a].get(e, 0)).rjust(8) for e in effs))
        print("opponent-only triggers:", sum(tot.values()), " cards:", len({t["card"]["name"] for t in T if t["who"] == "OPP"}))
        print("any-player triggers:", sum(1 for t in T if t["who"] == "ANY"))
    elif mode == "list":
        act = sys.argv[2]
        want = [a for a in sys.argv[3:] if not a.startswith("--") and not a.isdigit() and a.upper() != (ci or "").upper()]
        rows = [t for t in T if t["act"] == act and (t["who"] == "OPP" or "--any" in sys.argv)
                and (not want or t["effs"] & set(want)) and not ("--nolimit" in sys.argv and t["limit"])]
        rows.sort(key=lambda t: vc.get(t["card"]["name"], 0))
        for t in rows:
            print(row(t, vc))
        print(len(rows), file=sys.stderr)
    elif mode == "loopy":
        g = collections.defaultdict(list)
        for t in T:
            if t["who"] == "OPP" and t["effs"] & LOOPY and not t["limit"]:
                g[t["act"]].append(t)
        for a in sorted(g, key=lambda k: -len(g[k])):
            print(f"\n##### {a}: {len(g[a])}")
            for t in sorted(g[a], key=lambda t: vc.get(t["card"]["name"], 0)):
                print(row(t, vc))


if __name__ == "__main__":
    main()
