"""Two-card loops inside one colour identity, by resource.

usage: python3 loops_in_identity.py IDENT RESULT [--max-mv N] [--no-colourless] [--trig-only]
  IDENT   colours allowed, e.g. b, gu, w (colourless cards are always allowed unless --no-colourless)
  RESULT  the event the loop must make at least once: draw, lose_opp, token, mana, etb, dies

Every ability is split into what starts it and what it makes:
  - a triggered ability ("When/Whenever/At X, Y") starts on the events tagged in X;
  - an activated ability ("COST: Y") starts when you choose, but its cost needs resources: {T} needs
    an untap, mana symbols need mana, "pay N life" needs life, "sacrifice" needs something to
    sacrifice; and paying the cost is itself an event (you lose life, a creature dies, it taps).
A pair A, B is printed when A's output (effect or cost event) starts or pays for B, and B's output
starts or pays for A, and the RESULT event appears in either output. Tagging is generous: read
every pair. Abilities limited to once each turn are marked ONCE.
"""
import gzip, json, os, re, sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
DATA = os.path.join(ROOT, "data", "scryfall", "oracle-cards.jsonl.gz")

# what a trigger condition listens for
COND = {
    "draw": r"\b(you draw|draws? (a|your)|a player draws)",
    "lose_you": r"you lose life|you pay life",
    "gain": r"you gain life|you gain \d+ or more life",
    "lose_opp": r"(an opponent|a player|each opponent|opponents?) loses? life|(opponent|player) is dealt damage|deals? damage to (an opponent|a player)",
    "etb": r"(creature|creatures|permanent|artifact|token|nontoken creature|another creature|this creature|~)( you control)? enters|enters the battlefield|you create .{0,30}tokens?",
    "token": r"you create .{0,30}tokens?|tokens? (you control )?enters?",
    "dies": r"\bdies\b|put into (a|your) graveyard from the battlefield|you sacrifice",
    "cast": r"you cast|casts? a spell",
    "land": r"lands? (you control )?enters|landfall",
    "tap": r"becomes tapped|you tap",
    "untap": r"becomes untapped|you untap",
    "discard": r"you discard|discards? a card",
    "ctr": r"counters? (is|are) put|put .{0,30}counters? on|you proliferate",
    "mill": r"put into (a|your) graveyard from (your|a) library|mills?",
    "leave": r"leaves the battlefield",
    "spend": r"you spend|mana is spent|you tap a .{0,20}for mana|is tapped for mana",
}
# what an effect makes
EFF = {
    "draw": r"\bdraws? (a|an|one|two|three|four|x|that many|cards)\b|draw (a|that many|x|two|cards)",
    "lose_you": r"you lose \S+ life|you lose life|pay \S+ life",
    "gain": r"you gain \S+ life|you gain life|gain that much life",
    "lose_opp": r"(each opponent|target opponent|target player|that player|each player|defending player) loses|deals? \S+ damage to (any target|target opponent|each opponent|target player|each player|that player|each other player)|deals that much damage",
    "etb": r"create .{0,60}tokens?|return .{0,60}to the battlefield|put .{0,60}onto the battlefield",
    "token": r"create .{0,60}tokens?",
    "dies": r"\bsacrifice (a|an|another|it|this|that|target|two)\b|\bdestroy\b|deals? \S+ damage to (target|each) creature",
    "cast": r"\b(you may )?cast (it|that|a copy|the copy|copies|target)|copy (it|that|target) (spell|instant)",
    "land": r"put .{0,40}lands? .{0,30}onto the battlefield|play (an additional|that) land",
    "tap": r"\btap (target|it|that|this|up to|an untapped)",
    "untap": r"\buntap (target|it|that|this|all|each|up to|another)",
    "discard": r"discards? (a|that|x|two|cards)",
    "ctr": r"put .{0,40}counters? on|proliferate|enters with .{0,30}counters?",
    "mill": r"\bmills?\b",
    "mana": r"\badd (\{|one mana|mana|x mana|that much|an amount)|create .{0,30}(treasure|gold|powerstone)",
    "bounce": r"return .{0,50}to (its owner's|their owner's|your) hand",
}
CONDX = {k: re.compile(v, re.I) for k, v in COND.items()}
EFFX = {k: re.compile(v, re.I) for k, v in EFF.items()}
ONCE = re.compile(r"only once each turn|first time each turn|for the first time|triggers only once|second card each turn|third card each turn|activate only once", re.I)


def text_of(c):
    if c.get("oracle_text"):
        return c["oracle_text"]
    return "\n".join(f.get("oracle_text", "") for f in c.get("card_faces", []))


def abilities(name, text):
    """yield (kind, starts, needs, outputs, once, line)"""
    t = re.sub(r"\([^)]*\)", "", text).replace(name, "~")
    for line in t.split("\n"):
        line = line.strip()
        once = bool(ONCE.search(line))
        m = re.match(r"^(?:[^—:]*— )?(whenever|when|at) ([^,]+), (.*)$", line, re.I)
        if m:
            cond, eff = m.group(2), m.group(3)
            starts = {k for k, rx in CONDX.items() if rx.search(cond)}
            if m.group(1).lower() == "at":
                starts = set()  # beginning-of-step triggers don't loop
            outs = {k for k, rx in EFFX.items() if rx.search(eff)}
            if starts and outs:
                yield ("trig", starts, set(), outs, once, line)
            continue
        m = re.match(r"^([^:\"]{1,80}): (.*)$", line)
        if m and re.search(r"\{|sacrifice|pay|exile|remove|discard|tap", m.group(1), re.I):
            cost, eff = m.group(1), m.group(2)
            needs, outs = set(), {k for k, rx in EFFX.items() if rx.search(eff)}
            if re.search(r"\{T\}|\{Q\}", cost):
                needs.add("untap"); outs.add("tap")
            if re.search(r"\{[0-9XWUBRGC]", cost):
                needs.add("mana")
            if re.search(r"pay \S+ life", cost, re.I):
                needs.add("gain"); outs.add("lose_you")
            if re.search(r"sacrifice", cost, re.I):
                needs.add("etb"); outs.add("dies")
            if re.search(r"discard", cost, re.I):
                needs.add("draw"); outs.add("discard")
            if re.search(r"remove .{0,20}counter", cost, re.I):
                needs.add("ctr")
            if outs:
                yield ("act", {"activate"}, needs, outs, once or bool(re.search("activate only once|sorcery", line, re.I)), line)


def load(ident, max_mv, colourless):
    allowed = set(ident.upper())
    out = []
    with gzip.open(DATA, "rt") as f:
        for line in f:
            c = json.loads(line)
            if c.get("legalities", {}).get("commander") != "legal":
                continue
            ci = set(c.get("color_identity", []))
            if not ci <= allowed or (not ci and not colourless):
                continue
            if c.get("cmc", 0) > max_mv:
                continue
            abil = list(abilities(c["name"], text_of(c)))
            if abil:
                out.append((c["name"], c.get("edhrec_rank") or 99999, "".join(sorted(ci)) or "C", abil))
    return out


def feeds(a_outs, b):
    """does output set a_outs start ability b or pay what it needs?"""
    kind, starts, needs, _, _, _ = b
    if kind == "trig":
        return starts & a_outs
    return needs & a_outs if needs else {"free"}


def main():
    ident, result = sys.argv[1], sys.argv[2]
    max_mv = int(sys.argv[sys.argv.index("--max-mv") + 1]) if "--max-mv" in sys.argv else 99
    cards = load(ident, max_mv, "--no-colourless" not in sys.argv)
    flat = [(n, r, ci, ab) for n, r, ci, abil in cards for ab in abil]
    by_start = defaultdict(list)
    for x in flat:
        for k in (x[3][1] if x[3][0] == "trig" else x[3][2] or {"free"}):
            by_start[k].append(x)
    seen = set()
    rows = []
    trig_only = "--trig-only" in sys.argv
    for a in flat:
        if a[3][0] == "act" and (not a[3][2] or trig_only):
            continue  # free activated abilities pair with everything
        for k in a[3][3]:
            for b in by_start.get(k, []):
                if b[0] == a[0] or (b[3][0] == "act" and (not b[3][2] or trig_only)):
                    continue
                back = feeds(b[3][3], a[3])
                if not back:
                    continue
                if result not in (a[3][3] | b[3][3]):
                    continue
                if a[2] == "C" and b[2] == "C":
                    continue  # colourless pairs are not this seed's business
                key = tuple(sorted((a[0], b[0])))
                if key in seen:
                    continue
                seen.add(key)
                once = " ONCE" if a[3][4] or b[3][4] else ""
                rows.append((min(a[1], b[1]) + max(a[1], b[1]) / 10, a, b, k, back, once))
    rows.sort(key=lambda r: r[0])
    for _, a, b, k, back, once in rows:
        print(f"{a[0]} ({a[2]}) [{k}->] {b[0]} ({b[2]}) [{'/'.join(sorted(back))}->]{once}")
        print(f"    A: {a[3][5][:220]}")
        print(f"    B: {b[3][5][:220]}")
    print(len(rows), "pairs", file=sys.stderr)


if __name__ == "__main__":
    main()
