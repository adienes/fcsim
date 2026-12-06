"""Find 2- and 3-card loops through noncreature token kinds.

Every Commander-legal card is split into abilities: triggered ("Whenever X, Y"), activated
("cost: effect"), token-adding replacements ("those tokens plus an additional Food token") and type
grants ("Artifacts you control are Foods"). Each becomes an edge from the resource it listens for
or spends to the resources it makes. Resources are token events (a Food enters, a Clue is
sacrificed, an artifact enters, a token enters, ...) plus a few others (+1/+1 counter put, explore,
land enters, life gained, card drawn, mana). Making a Food also counts as an artifact entering and a
token entering; sacrificing a Food also counts as sacrificing an artifact, a token and a permanent.
The tokens' own abilities (Food: {2},{T}, sacrifice: gain 3 life, and so on) are free extra edges.

A cycle is printed when it returns to its start, uses at most N cards (default 3), and passes
through at least one node of a non-Treasure token kind. Tagging is generous: read every hit.

usage: uv run python combos/token-kinds/scripts/token_loops.py [--max 3] [--kind Food] [--card NAME]
"""
import re, sys, collections
sys.path.insert(0, "combos/token-kinds/scripts")
from count_tokens import cards, text

ART_KINDS = ["Food", "Clue", "Blood", "Map", "Junk", "Powerstone", "Incubator", "Lander", "Gold",
             "Mutagen", "Heartwood", "Vibranium", "Treasure"]
ENCH_KINDS = ["Shard", "Role"]
KINDS = ART_KINDS + ENCH_KINDS
PL = {"Blood": "Blood", "Junk": "Junk", "Gold": "Gold", "Vibranium": "Vibranium"}
def kp(k):
    return PL.get(k, k + "s?")

NUM = r"(a|an|one|two|three|four|five|six|x|that many|another|one or more|any number of)"
ONCE = re.compile(r"(only once each turn|first time each turn|for the first time|triggers only once|do this only once|activate only once|second card each turn|second spell each turn|once each turn|only during your turn)", re.I)

# What a trigger condition listens for.
def cond_tags(c):
    c = c.lower()
    out = set()
    for k in KINDS:
        p = kp(k).lower()
        if re.search(r"\b%s\b[^,]*\b(enters?|enter)\b" % p, c) or re.search(r"you create [^,]*\b%s\b" % p, c):
            out.add("enter_" + k)
        if re.search(r"you sacrifice [^,]*\b%s\b" % p, c) or re.search(r"\b%s\b[^,]*(is|are) put into (a|your) graveyard" % p, c):
            out.add("sac_" + k)
    if re.search(r"you investigate", c): out.add("enter_Clue")
    if re.search(r"you incubate", c): out.add("enter_Incubator")
    nontoken = "nontoken" in c
    if not nontoken:
        if re.search(r"artifacts? (token )?(you control )?(enters?|enter)\b", c) or re.search(r"you create [^,]*artifact", c):
            out.add("enter_artifact")
        if re.search(r"tokens? (you control )?(enters?|enter)\b", c) or re.search(r"you create (a|one or more) tokens?", c):
            out.add("enter_token")
        if re.search(r"(another |a |one or more )?(other )?creatures? (you control )?(enters?|enter)\b", c) and "opponent" not in c:
            out.add("enter_creature")
        if re.search(r"you sacrifice [^,]*\b(artifacts?|permanents?)\b", c) or re.search(r"\bartifacts? (you control )?(is|are) put into (a|your) graveyard", c) or re.search(r"artifacts? (you control )?leaves?", c):
            out.add("sac_artifact")
        if re.search(r"you sacrifice [^,]*\b(tokens?|permanents?)\b", c) or re.search(r"tokens? (you control )?leaves?", c):
            out.add("sac_token")
    if re.search(r"\+1/\+1 counters? (is|are) put on", c) or re.search(r"you put [^,]*\+1/\+1 counters? on", c): out.add("counter")
    if re.search(r"\bexplores?\b", c): out.add("explore")
    if re.search(r"\byou gain life\b", c): out.add("gain")
    if re.search(r"\byou draw\b", c): out.add("draw")
    if re.search(r"\byou discard\b", c): out.add("discard")
    if re.search(r"lands? (you control )?(enters?|enter)\b", c) and "opponent" not in c: out.add("land")
    if re.search(r"becomes? tapped", c): out.add("tapped")
    return out

# What an effect makes.
def eff_tags(e):
    e0 = e
    e = e.lower()
    out = set()
    for k in KINDS:
        if re.search(r"create[^.]*\b%s\b tokens?" % kp(k).lower(), e) or re.search(r"create[^.]*\b%s\b token" % kp(k).lower(), e):
            out.add("enter_" + k)
    if re.search(r"\binvestigates?\b", e): out.add("enter_Clue")
    if re.search(r"\bincubates?\b", e): out.add("enter_Incubator")
    if re.search(r"\brole token\b", e): out.add("enter_Role")
    if re.search(r"\bcreates?\b[^.]*\btokens?\b", e) or re.search(r"(investigate|incubate)", e):
        out.add("enter_token")
        if re.search(r"artifact[^.]*token|token[^.]*artifact", e) or any(("enter_" + k) in out for k in ART_KINDS) or "investigate" in e or "incubate" in e:
            out.add("enter_artifact")
        if re.search(r"creature tokens?|token that's a copy", e):
            out.add("enter_creature")
    if re.search(r"\+1/\+1 counters? on", e) or re.search(r"\bproliferate\b", e): out.add("counter")
    if re.search(r"\bexplores?\b", e): out.add("explore")
    if re.search(r"\byou gain\b[^.]*\blife\b|\bgain \d+ life\b", e): out.add("gain")
    if re.search(r"\bdraws? (a|an|one|two|three|x|that many)? ?cards?\b", e): out.add("draw")
    if re.search(r"\badd (\{|one mana|two mana|three mana|x mana|that much|an amount)", e): out.add("mana")
    if re.search(r"\buntap\b", e): out.add("untap")
    if re.search(r"(put [^.]*lands? cards?[^.]*onto the battlefield|search your library for [^.]*land[^.]*onto the battlefield)", e): out.add("land")
    if re.search(r"\bsacrifices? (a|an|another) ", e): out.add("sac_any")
    return out

def cost_tags(cost):
    c = cost.lower()
    out = set()
    for k in KINDS:
        if re.search(r"sacrifice %s[^,]*\b%s\b" % (NUM, kp(k).lower()), c) or re.search(r"\bforage\b", c) and k == "Food":
            out.add("enter_" + k)
        if re.search(r"tap (two |an |one |x )?untapped %s\b" % kp(k).lower(), c):
            out.add("tapK_" + k)
    if re.search(r"sacrifice %s (other )?[^,]*\bartifacts?\b" % NUM, c): out.add("enter_artifact")
    if re.search(r"sacrifice %s (other )?[^,]*\b(tokens?|permanents?|nonland permanents?)\b" % NUM, c):
        out.add("enter_artifact"); out.add("enter_token")
    if re.search(r"sacrifice %s (other )?[^,]*\bcreatures?\b" % NUM, c): out.add("enter_creature")
    return out

def abilities(t):
    t = re.sub(r"\([^)]*\)", "", t)
    for line in t.split("\n"):
        line = line.strip()
        if not line:
            continue
        once = bool(ONCE.search(line))
        m = re.match(r"^(?:[^—\"]*— )?(whenever|when|at) ([^,]+), (.*)$", line, re.I)
        if m:
            yield ("trig", m.group(2), m.group(3), once, line)
            continue
        m = re.match(r"^(?:[^—\"]*— )?([^:\"]*(\{|[Ss]acrifice|[Tt]ap |[Ff]orage|[Rr]emove|[Pp]ay|[Dd]iscard)[^:\"]*): (.*)$", line)
        if m:
            yield ("act", m.group(1), m.group(3), once, line)
            continue
        yield ("static", "", line, once, line)

def edges_for(c):
    """Yield (src, dsts, kind, note) edges for one card."""
    t = text(c)
    for kind, a, b, once, line in abilities(t):
        if kind == "trig":
            first = c["name"].split(" // ")[0].split(",")[0].lower()
            al = a.lower()
            if (re.search(r"\bthis (creature|artifact|enchantment|vehicle|permanent|land|equipment|spacecraft|planeswalker)\b|\b%s\b" % re.escape(first), al)
                    and not re.search(r"\b(or|and/or) (another|one or more|other)\b", al)):
                continue
            src = cond_tags(a)
            dst = eff_tags(b)
            for s in src:
                if dst:
                    yield s, dst, "trig", once, line
        elif kind == "act":
            src = cost_tags(a)
            dst = eff_tags(b)
            free = not re.search(r"\{[0-9XWUBRGC]", a)
            tap = "{T}" in a
            for s in [x for x in src if x.startswith("tapK_")]:
                yield "enter_" + s[5:], dst, "act-tapK", once, line
            src = {x for x in src if not x.startswith("tapK_")}
            sac_srcs = {s for s in src if s.startswith("enter_")}
            for s in sac_srcs:
                # spending one: that is a sacrifice event as well
                k = s[len("enter_"):]
                d = set(dst) | {"sac_" + k}
                if k in ART_KINDS: d |= {"sac_artifact", "sac_token"}
                if k == "artifact": d |= {"sac_artifact"}
                if k == "token": d |= {"sac_token"}
                yield s, d, "act" + ("-free" if free else "") + ("-tap" if tap else ""), once, line
            for s in src - sac_srcs:
                yield s, dst, "act", once, line
        else:
            l = line.lower()
            m = re.search(r"(tokens?|artifact tokens?|creature tokens?) would be created[^.]*(plus|instead)[^.]*\b(an additional |a |that many )?([a-z0-9/ ]*?)\b(food|clue|mutagen|map|treasure|squirrel|frog|soldier|thopter)", l) or \
                re.search(r"you would create (one or more )?(artifact )?tokens?, (you may )?(instead )?create [^.]*\b(food|clue|mutagen|map|treasure)", l)
            if m and "would create" in l or m:
                kk = m.group(m.lastindex).capitalize()
                src = "enter_artifact" if "artifact token" in l else ("enter_creature" if "creature token" in l else "enter_token")
                dst = {"enter_token"}
                if kk in KINDS:
                    dst |= {"enter_" + kk, "enter_artifact"}
                else:
                    dst |= {"enter_creature"}
                    if kk == "Thopter": dst.add("enter_artifact")
                yield src, dst, "adder", once, line
            if "academy manufactor" in c["name"].lower() or re.search(r"would create a (clue|food|treasure) token, instead create", l):
                for k in ["Clue", "Food", "Treasure"]:
                    if re.search(k.lower(), l):
                        yield "enter_" + k, {"enter_Clue", "enter_Food", "enter_Treasure", "enter_artifact", "enter_token"}, "adder", once, line
            m = re.search(r"\b(artifacts|other creatures|creatures) (you control )?are (foods|clues|food artifacts)", l)
            if m:
                k = "Food" if "food" in m.group(3) else "Clue"
                base = "artifact" if m.group(1) == "artifacts" else "creature"
                yield "enter_" + base, {"enter_" + k}, "grant", once, line
                yield "sac_" + ("artifact" if base == "artifact" else "creature"), {"sac_" + k}, "grant", once, line

# The tokens' own abilities.
INNATE = [
    ("enter_Food", {"sac_Food", "sac_artifact", "sac_token", "gain"}, "Food: {2},{T},sac: gain 3"),
    ("enter_Clue", {"sac_Clue", "sac_artifact", "sac_token", "draw"}, "Clue: {2},sac: draw"),
    ("enter_Blood", {"sac_Blood", "sac_artifact", "sac_token", "draw", "discard"}, "Blood: {1},{T},discard,sac: draw"),
    ("enter_Map", {"sac_Map", "sac_artifact", "sac_token", "explore"}, "Map: {1},{T},sac: explore (sorcery)"),
    ("enter_Junk", {"sac_Junk", "sac_artifact", "sac_token"}, "Junk: {T},sac: impulse (sorcery)"),
    ("enter_Lander", {"sac_Lander", "sac_artifact", "sac_token", "land"}, "Lander: {2},{T},sac: basic land"),
    ("enter_Mutagen", {"sac_Mutagen", "sac_artifact", "sac_token", "counter"}, "Mutagen: {1},{T},sac: +1/+1 counter (sorcery)"),
    ("enter_Treasure", {"sac_Treasure", "sac_artifact", "sac_token", "mana"}, "Treasure: {T},sac: mana"),
    ("enter_Gold", {"sac_Gold", "sac_artifact", "sac_token", "mana"}, "Gold: sac: mana"),
    ("enter_Shard", {"sac_Shard", "sac_token", "draw"}, "Shard: {2},sac: scry, draw"),
    ("enter_Powerstone", {"mana"}, "Powerstone: {T}: C (artifact only)"),
    ("enter_Heartwood", {"mana"}, "Heartwood: {T}: R/G"),
    ("enter_Vibranium", {"mana"}, "Vibranium: {T}: C (artifact only)"),
]
# Upward closure: an event of a specific kind is also the generic events.
def closure(nodes):
    out = set(nodes)
    for n in list(nodes):
        if n.startswith("enter_"):
            k = n[6:]
            if k in ART_KINDS: out |= {"enter_artifact", "enter_token"}
            if k in ENCH_KINDS: out |= {"enter_token"}
        if n.startswith("sac_"):
            k = n[4:]
            if k in ART_KINDS: out |= {"sac_artifact", "sac_token"}
    return out

INNATE_COST = {"Food": 2, "Clue": 2, "Blood": 1, "Map": 1, "Junk": 0, "Lander": 2, "Mutagen": 1,
               "Treasure": -1, "Gold": -1, "Shard": 2, "Powerstone": -1, "Heartwood": -1, "Vibranium": -1}

def mana_in(cost_text):
    n = 0
    for sym in re.findall(r"\{([^}]+)\}", cost_text):
        if sym.isdigit(): n += int(sym)
        elif sym in "WUBRGC" or "/" in sym: n += 1
    return n

def mana_out(eff):
    e = eff.lower()
    m = re.search(r"\badd ((\{[wubrgc]\})+)", e)
    if m: return len(re.findall(r"\{", m.group(1)))
    if re.search(r"add (one|1) mana", e): return 1
    if re.search(r"add two mana", e): return 2
    if re.search(r"add three mana", e): return 3
    if re.search(r"create (a|one) treasure", e): return 0  # Treasure counted via innate edge
    return 0

def edge_cost(kind, line, name):
    """Net mana an edge costs (negative = makes mana)."""
    if kind == "innate":
        k = name.strip("()").split(" ")[0]
        return INNATE_COST.get(k, 0)
    if kind.startswith("act"):
        cost, _, eff = line.partition(": ")
        return mana_in(cost) - mana_out(eff)
    if kind == "trig":
        m = re.search(r"you may pay ((\{[^}]+\})+)", line)
        c = mana_in(m.group(1)) if m else 0
        _, _, eff = line.partition(", ")
        return c - mana_out(eff)
    return 0

def main():
    maxn = int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else 3
    want_kind = sys.argv[sys.argv.index("--kind") + 1] if "--kind" in sys.argv else None
    want_card = sys.argv[sys.argv.index("--card") + 1] if "--card" in sys.argv else None
    edges = collections.defaultdict(list)   # src -> [(dsts, card, kind, once, line)]
    meta = {}
    for c in cards():
        if "Token" in c.get("type_line", "") or c.get("layout") in ("token", "emblem"):
            continue
        for s, d, kind, once, line in edges_for(c):
            edges[s].append((closure(d), c["name"], kind, once, line))
            meta[c["name"]] = c
    for s, d, note in INNATE:
        edges[s].append((closure(d), "(" + note.split(":")[0] + " token)", "innate", False, note))
    special = {"enter_" + k for k in KINDS if k != "Treasure"} | {"sac_" + k for k in KINDS if k != "Treasure"}
    if want_kind:
        special = {"enter_" + want_kind, "sac_" + want_kind}
    found = set()
    global MAXCOST, EXCLUDE
    EXCLUDE = sys.argv[sys.argv.index("--exclude") + 1].split(";") if "--exclude" in sys.argv else []
    MAXCOST = int(sys.argv[sys.argv.index("--maxcost") + 1]) if "--maxcost" in sys.argv else 0
    def dfs(start, node, path, cards_used):
        for dsts, name, kind, once, line in edges.get(node, []):
            if name in [p[1] for p in path] and kind != "innate":
                continue
            ncards = cards_used + (0 if kind == "innate" else 1)
            if ncards > maxn:
                continue
            step = (node, name, kind, once, line)
            if start in dsts and path:
                cyc = path + [step]
                nodes = {p[0] for p in cyc}
                if any(x.lower() in p[1].lower() for p in cyc for x in EXCLUDE):
                    pass
                elif nodes & special and (not want_card or any(want_card.lower() in p[1].lower() for p in cyc)):
                    key = frozenset(p[1] for p in cyc if p[3] != "innate" or True)
                    if key not in found:
                        found.add(key)
                        if all(p[2] in ("adder", "grant") for p in cyc):
                            continue
                        if "--keep-tap" not in sys.argv and any("-tap" in p[2] and p[2] != "innate" for p in cyc):
                            continue
                        if any(re.search(r"(first or second time|on the bottom of its owner's library|whenever you attack|attacks|deals combat damage|at the beginning of)", p[4], re.I) for p in cyc):
                            continue
                        cost = sum(edge_cost(p[2], p[4], p[1]) for p in cyc)
                        if cost > MAXCOST:
                            continue
                        flags = [f"cost={cost}"]
                        if any(p[3] for p in cyc):
                            if "--once" not in sys.argv:
                                continue
                            flags.append("ONCE")
                        print(" -> ".join(f"[{p[0]}] {p[1]}" for p in cyc) + (f"  {' '.join(flags)}" if flags else ""))
                        for p in cyc:
                            print(f"      {p[1]} ({p[2]}): {p[4][:170]}")
            if len(path) < maxn + 2:
                for d in dsts:
                    if d not in {p[0] for p in path} and d != node:
                        dfs(start, d, path + [step], ncards) if False else None
                for d in dsts:
                    if d != start and d not in {p[0] for p in path} and d != node:
                        dfs(start, d, path + [step], ncards)
    for start in sorted(special):
        if start in edges:
            dfs(start, start, [], 0)

if __name__ == "__main__":
    main()
