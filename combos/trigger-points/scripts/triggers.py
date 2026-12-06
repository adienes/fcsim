"""Classify every triggered ability by trigger point and loop-closing effect.

usage:
  python3 -I triggers.py matrix [--vcmax N] [--before YYYY-MM-DD]
      count abilities per (trigger point, effect), common trigger points last
  python3 -I triggers.py list TRIGGER [EFFECT] [--vcmax N] [--before YYYY-MM-DD] [--ci WUBRG]
      the cards with that trigger point (and effect), Spellbook count, first print date, price

Each card's text has reminder text dropped and its own name replaced by ~. A triggered ability is a
sentence starting "When", "Whenever" or "At" (after an optional ability word), or an exploit or
casualty keyword with its follow-up. The trigger clause runs to the first comma. Spellbook counts
come from role-swaps' sb_allcards.py output (cards missing have 0).
"""
import collections, gzip, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data/scryfall/oracle-cards.jsonl.gz"
COUNTS = Path("/private/tmp/claude-501/s/956531501500/scratchpad/sb_allcards.jsonl")

# trigger points Spellbook's features key on, then the unusual ones (first match wins)
TRIGGERS = [
    ("exploit", r"exploits"),
    ("casualty", r"casualty|when you do, copy this spell"),
    ("face-up", r"turned face up|turn ~ face up"),
    ("face-down", r"turned face down"),
    ("attached", r"becomes? attached|become attached|becomes? equipped|becomes? enchanted|equipped creature becomes|whenever you attach|equip ability"),
    ("becomes-tapped", r"becomes tapped|become tapped|whenever you tap (?!.*for mana)"),
    ("tapped-for-mana", r"is tapped for mana|tap [^,]* for mana"),
    ("inspired", r"becomes untapped|become untapped"),
    ("you-sacrifice", r"whenever (you|a player|an opponent|one or more players?) sacrifices?|whenever you sacrifice"),
    ("cycle", r"\bcycles?\b|\bcycled\b"),
    ("discard", r"\bdiscards?\b"),
    ("land-to-gy", r"land (card )?(is put|goes) into|lands? [^,]*put into [^,]*graveyard from the battlefield"),
    ("targeted", r"becomes? the target"),
    ("ltb", r"leaves? the battlefield"),
    ("enrage", r"is dealt damage|are dealt damage|dealt damage"),
    ("blocks", r"\bblocks?\b|becomes blocked|blocked by"),
    ("to-gy-anywhere", r"put into (a|your|an opponent's) graveyard from anywhere|into a graveyard from anywhere"),
    ("counter-put", r"counters? (is|are) put on|put one or more [^,]* counters|counters? (is|are) removed|remove[sd]? [^,]*counters?"),
    ("transforms", r"transforms?\b"),
    ("exiled", r"is (put into|exiled)|put into exile|cards? (is|are) exiled"),
    ("crew-saddle", r"\bcrews?\b|\bsaddles?\b|becomes crewed|becomes saddled"),
    ("activate", r"activate an? |activates? an? "),
    ("lifegain", r"gains? life|gain life"),
    ("draw", r"\bdraws?\b"),
    ("mill-surveil-scry", r"\bmills?\b|surveil|scry"),
    ("counter-spell", r"countered"),
    ("token-created", r"create one or more|tokens? (are|is) created|create a token"),
    ("monstrous-renown", r"monstrous|renowned|mutates|evolves|explores|adapt"),
    ("damage-dealt", r"deals (combat )?damage|deals [^,]*damage"),
    ("controller-change", r"gain control|changes? control"),
    ("expend-crime-etc", r"expend|commit a crime|roll|flip|venture|dungeon|initiative|ring tempts|day|night|become the monarch"),
    # the common ones Spellbook's features key on
    ("dies", r"\bdies\b|\bdie\b|put into (a|your) graveyard from the battlefield"),
    ("enters", r"\benters?\b|landfall"),
    ("cast", r"\bcasts?\b|copy (a|an|that) [^,]*spell"),
    ("attacks", r"\battacks?\b"),
    ("phase-step", r"beginning of|end step|upkeep|each combat|draw step|cleanup"),
]
COMMON = {"dies", "enters", "cast", "attacks", "phase-step"}

EFFECTS = [
    ("untap", r"\buntap (target|another|up to|all|each|~|it|that|two|three|x|those|enchanted|equipped|one|any)|\buntap them"),
    ("copy-token", r"token that's a copy|tokens that are copies|copy of (target|another|that|it|~|enchanted)"),
    ("copy-spell-ability", r"copy (that|target|it|this)( [a-z]+)? (spell|ability)|copy it\b|copy that"),
    ("blink", r"exile [^.]*\. (then )?return (it|that card|those cards|the exiled card)|exile [^.]*, then return"),
    ("return-bf", r"return [^.]*to the battlefield|put [^.]*onto the battlefield"),
    ("return-hand", r"return [^.]*to (its|their) owner'?s?'? hands?|return [^.]*(from (your|a) graveyard )?to your hand"),
    ("mana", r"\badd \{|\badd (one|two|three|x|an amount|that much)|\badd [^.]*mana"),
    ("treasure", r"treasure"),
    ("token", r"\bcreate\b"),
    ("counter", r"put (a|an|one|two|x|that many|n) [^.]*counters? on"),
    ("draw", r"\bdraws? (a|two|three|x|that many|cards?)"),
    ("extra-combat-turn", r"additional (combat|turn)|extra (combat|turn)"),
    ("haste", r"gains? haste"),
]

ABILITY_WORD = r"(?:[A-Z][\w' ]+ — )?"
TRIG_START = re.compile(r"(?:^|(?<=[.\n] )|\n)" + ABILITY_WORD + r"((?:When|Whenever|At)\b[^,]*),\s*([^\n]*)")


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


def abilities(c):
    """yield (trigger_point, trigger_clause, effect_text, effects set)"""
    t = norm_text(c)
    kws = {k.lower() for k in c.get("keywords", [])}
    for m in TRIG_START.finditer(t):
        clause, eff = m.group(1), m.group(2)
        tp = classify_trigger(clause)
        yield tp, clause, eff, classify_effect(eff)
    if "casualty" in kws:
        yield "casualty", "casualty", "copy this spell", {"copy-spell-ability"}


def classify_trigger(clause):
    cl = clause.lower()
    for name, rx in TRIGGERS:
        if re.search(rx, cl):
            return name
    return "other"


def classify_effect(eff):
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


def arg(name, default=None, cast=str):
    if name in sys.argv:
        return cast(sys.argv[sys.argv.index(name) + 1])
    return default


def cards():
    for line in gzip.open(DATA, "rt"):
        c = json.loads(line)
        if c.get("legalities", {}).get("commander") != "legal":
            continue
        if c.get("layout") in ("token", "art_series", "emblem", "double_faced_token"):
            continue
        yield c


def main():
    mode = sys.argv[1]
    vcmax = arg("--vcmax", 10**9, int)
    before = arg("--before", "9999", str)
    ci = arg("--ci")
    vc = load_counts()
    if mode == "matrix":
        m = collections.defaultdict(collections.Counter)
        for c in cards():
            n = vc.get(c["name"], 0)
            if n > vcmax or c.get("released_at", "") >= before:
                continue
            seen = set()
            for tp, clause, eff, effs in abilities(c):
                for e in effs or {"(none)"}:
                    if (tp, e) not in seen:
                        m[tp][e] += 1
                        seen.add((tp, e))
        effs = [e for e, _ in EFFECTS] + ["(none)"]
        print("trigger".ljust(18) + "".join(e[:8].rjust(9) for e in effs))
        order = sorted(m, key=lambda k: (k in COMMON, -sum(m[k].values())))
        for tp in order:
            print(tp.ljust(18) + "".join(str(m[tp].get(e, 0)).rjust(9) for e in effs))
    elif mode == "list":
        want_tp = sys.argv[2]
        want_e = sys.argv[3] if len(sys.argv) > 3 and not sys.argv[3].startswith("--") else None
        rows = []
        for c in cards():
            n = vc.get(c["name"], 0)
            if n > vcmax or c.get("released_at", "") >= before:
                continue
            if ci and not set(c.get("color_identity", [])) <= set(ci.upper()):
                continue
            for tp, clause, eff, effs in abilities(c):
                if tp != want_tp or (want_e and want_e not in effs):
                    continue
                price = (c.get("prices") or {}).get("usd")
                rows.append((n, c.get("released_at", "")[:7], c["name"], "".join(c.get("color_identity", [])),
                             c.get("mana_cost") or (faces(c)[0].get("mana_cost")), price, clause, eff))
        rows.sort(key=lambda r: (r[0], r[1]))
        for n, rel, name, cid, cost, price, clause, eff in rows:
            print(f"[{n:>4}] {rel} {name} [{cid} {cost} ${price}]\n        {clause}, {eff[:260]}")
        print(len(rows), "abilities", file=sys.stderr)


if __name__ == "__main__":
    main()
