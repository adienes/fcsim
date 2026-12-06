"""Mirror-loop search: self-watching triggers, their opponent-watching mirrors, and closers.

A known loop often has a WATCHER ("whenever you draw / discard / mill / lose life ..., get R") and a
CLOSER ("whenever R, [target] player draws / discards / mills ..."). The mirror swaps the watcher
for one that watches opponents ("whenever an opponent draws ...") and needs a closer that can aim
at an opponent with no choice for them.

usage:
  python3 -I mirror.py counts                    watchers by kind and side, with Spellbook coverage
  python3 -I mirror.py watchers KIND [self|opp|any] [-v]   list watchers of a kind
  python3 -I mirror.py closers KIND [-v]         abilities that make a player of your choice do KIND
  python3 -I mirror.py names KIND self [--min N] names of self-watchers with >= N Spellbook combos
Kinds: draw discard mill lose damage dies bounce sac gain cast token land counter exile tapped
Spellbook counts come from scratchpad/sb_allcards.jsonl (role-swaps' sb_allcards.py).
"""
import json, re, sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from cards import load, abilities  # noqa: E402

SBALL = Path("/private/tmp/claude-501/s/956531501500/scratchpad/sb_allcards.jsonl")

YOU = r"(?:you|your)"
OPP = r"(?:an opponent|opponents|each opponent|target opponent|your opponents|another player|a player other than you|a player|any player|each player|that player|its controller)"

# condition regexes per kind: (self, opp/any)
KINDS = {
    "draw": (r"\byou draw", r"(?:opponent|player)s? draws?|draws? (?:a|their) (?:first|second)"),
    "discard": (r"\byou discard|discard (?:a|one or more) cards?, |cards? (?:is|are) discarded by you",
                r"(?:opponent|player)s? discards?|discarded by an opponent|an opponent's hand"),
    "mill": (r"put into your graveyard from your library|\byou mill|leave your library|your library.*graveyard",
             r"(?:opponent|player)s? mills?|into (?:an opponent's|a player's|a|their) graveyard from (?:their|a|anywhere)|opponent's library"),
    "lose": (r"\byou lose life|\byou lose \d", r"(?:opponent|player)s? loses? (?:life|\d|exactly)|an opponent loses"),
    "damage": (r"deals? (?:combat )?damage to you\b|you(?:'re| are) dealt damage|you're dealt",
               r"deals? (?:combat )?damage to (?:an opponent|a player|that player|one or more (?:of your )?opponents|each opponent)|(?:opponent|player) is dealt damage"),
    "dies": (r"(?:creature|permanent|artifact|token)s? you control (?:dies|die|is put into a graveyard)|your creatures? die|nontoken creature you control dies",
             r"(?:creature|permanent|artifact|token)s? (?:an opponent controls|your opponents control|you don't control) (?:dies|die|is put into)|creature an opponent controls dies"),
    "bounce": (r"returned to your hand|return(?:s|ed)? to (?:its owner's|your) hand",
               r"returned to (?:an opponent's|its owner's|their owner's) hand|opponent controls is returned"),
    "sac": (r"\byou sacrifice", r"(?:opponent|player)s? sacrifices?"),
    "gain": (r"\byou gain life|\byou gain \d", r"(?:opponent|player)s? gains? life"),
    "cast": (r"\byou cast", r"(?:opponent|player)s? casts?"),
    "token": (r"\byou create", r"(?:opponent|player)s? creates?"),
    "land": (r"land(?:s)? (?:enters|you control enters)|landfall", r"land enters (?:under an opponent's|the battlefield under an opponent's)|opponent plays a land|land an opponent controls"),
    "counter": (r"counters? (?:is|are) put on (?:a permanent|a creature|permanents|creatures)? ?you control",
                r"counters? (?:is|are) put on (?:a permanent|a creature)? ?(?:an opponent controls|you don't control)"),
    "exile": (r"cards? (?:you own )?(?:is|are) put into exile from your", r"put into exile from (?:an opponent's|their)"),
    "tapped": (r"creature you control becomes tapped|you tap", r"creature an opponent controls becomes tapped|opponent taps"),
}


def sbcounts():
    d = {}
    if SBALL.exists():
        for line in SBALL.open():
            x = json.loads(line)
            d[x["name"]] = x["variantCount"]
            d[x["name"].split(" // ")[0]] = x["variantCount"]
    return d


def trig(a):
    m = re.match(r"^(?:Whenever|When|At)\b(.*?),\s*(.*)$", a, re.S)
    return (m.group(1), m.group(2)) if m else None


def side(kind, cond):
    s_rx, o_rx = KINDS[kind]
    lc = cond.lower()
    o = re.search(o_rx, lc)
    s = re.search(s_rx, lc)
    if o and re.search(r"opponent|you don't control|other than you", lc):
        return "opp"
    if o:
        return "any"
    if s:
        return "self"
    return None


def watchers(cards):
    out = []
    for c in cards:
        for a in abilities(c["_text"]):
            t = trig(a)
            if not t:
                continue
            cond, eff = t
            for k in KINDS:
                sd = side(k, cond)
                if sd:
                    lim = bool(re.search(r"only once each turn|first time|second (?:card|time)|this ability triggers only|each turn", a.lower()))
                    out.append(dict(card=c, kind=k, side=sd, cond=cond, eff=eff, ab=a, limit=lim))
    return out


FORCE = {
    "draw": r"(?:target player|target opponent|each player|each opponent|that player|target players|any number of target players|up to \w+ target (?:players|opponents)|chosen player)(?: each)?(?: may)? draws?",
    "discard": r"(?:target player|target opponent|each opponent|each player|that player|chosen player|target players)(?: each)?(?: may)? discards?",
    "mill": r"(?:target player|target opponent|each opponent|each player|that player|target players|up to \w+ target players)(?: each)?(?: may)? mills?|target player puts the top",
    "lose": r"(?:target player|target opponent|each opponent|each player|that player)(?: each)? loses? (?:\d+|x|that much|life)",
    "damage": r"deals? (?:\d+|x|that much|1) damage to (?:any target|target player|each player|each opponent|target opponent|that player)",
    "sac": r"(?:target player|target opponent|each opponent|each player|that player)(?: each)?(?: may)? sacrifices?",
    "gain": r"(?:target player|target opponent|each player|each opponent|that player)(?: each)?(?: may)? gains? (?:\d+|x|that much|life)",
    "token": r"(?:target opponent|target player|each opponent|each player|that player)(?: each)?(?: may)? creates?|under (?:target|an|that) opponent's control",
    "bounce": r"return target (?:nonland )?(?:permanent|creature|artifact|enchantment)s? to (?:its|their) owners?'? hands?",
    "dies": r"destroy target creature|target creature gets -\d+/-\d+|deals? \d+ damage to target creature",
    "cast": r"(?:target opponent|each opponent|that player)(?: may)? casts?",
}


def kind_of(c, a):
    m = re.match(r"^([^\"]*?):\s", a)
    if m and not a.startswith(("Whenever", "When", "At ")) and re.search(r"\{|Sacrifice|Pay|Tap|Remove|Discard|Exile|Return|^[+−-]?\d+$|^[+−-]X$", m.group(1)):
        cost = m.group(1)
        if re.match(r"^[+−-]?(\d+|X)$", cost.strip()):
            return "loyalty", cost
        k = "act"
        if "{T}" in cost or "{Q}" in cost:
            k += "+tap"
        if re.search(r"only once each turn|only as a sorcery|Activate only during your", a):
            k += "+limit"
        return k, cost
    if a.startswith(("Whenever", "When ", "At ")):
        if re.match(r"^When (?:CARDNAME|this \w+) enters", a):
            return "etb", ""
        return "trig", ""
    if re.search(r"Instant|Sorcery", c.get("type_line", "")):
        return "spell", c.get("mana_cost", "")
    return "static", ""


def closers(cards, kind):
    rx = re.compile(FORCE[kind], re.I)
    out = []
    for c in cards:
        for a in abilities(c["_text"]):
            if rx.search(a):
                k, cost = kind_of(c, a)
                if k in ("spell", "etb"):
                    continue
                pun = bool(re.search(r"\bmay\b|unless", a.lower()))
                out.append(dict(card=c, kind=k, cost=cost, ab=a, pun=pun))
    return out


def line(c, sb):
    n = sb.get(c["name"], sb.get(c["name"].split(" // ")[0], 0))
    return (f"{c['name']} [{''.join(c.get('color_identity', []))}] {c.get('mana_cost','')} sb={n} "
            f"edh={c.get('edhrec_rank')} ${(c.get('prices') or {}).get('usd')} {c.get('released_at')}")


def main():
    cards = load()
    sb = sbcounts()
    cmd = sys.argv[1]
    v = "-v" in sys.argv
    if cmd == "counts":
        W = watchers(cards)
        cnt = Counter((w["kind"], w["side"]) for w in W)
        cov = Counter((w["kind"], w["side"]) for w in W if sb.get(w["card"]["name"], 0) > 0)
        print("kind      self (in SB)   opp (in SB)   any (in SB)")
        for k in KINDS:
            print(f"{k:9s} " + "  ".join(f"{cnt[(k, s)]:5d} ({cov[(k, s)]:4d})" for s in ("self", "opp", "any")))
    elif cmd == "watchers":
        k = sys.argv[2]
        sides = sys.argv[3].split(",") if len(sys.argv) > 3 and not sys.argv[3].startswith("-") else ["self", "opp", "any"]
        W = [w for w in watchers(cards) if w["kind"] == k and w["side"] in sides]
        W.sort(key=lambda w: (w["side"], -sb.get(w["card"]["name"], 0)))
        for w in W:
            print(f"{w['side']:4s} {'LIM ' if w['limit'] else ''}{line(w['card'], sb)}")
            if v:
                print("     ", w["ab"][:400])
        print(len(W))
    elif cmd == "closers":
        k = sys.argv[2]
        F = closers(cards, k)
        F.sort(key=lambda f: (f["kind"], -sb.get(f["card"]["name"], 0)))
        for f in F:
            print(f"{f['kind']:12s} {f['cost'][:18]:18s} {'MAY ' if f['pun'] else ''}{line(f['card'], sb)}")
            if v:
                print("     ", f["ab"][:400])
        print(len(F))
    elif cmd == "names":
        k, s = sys.argv[2], sys.argv[3]
        mn = int(sys.argv[sys.argv.index("--min") + 1]) if "--min" in sys.argv else 1
        names = sorted({w["card"]["name"] for w in watchers(cards) if w["kind"] == k and w["side"] == s
                        and sb.get(w["card"]["name"], 0) >= mn})
        print("\n".join(names))


if __name__ == "__main__":
    main()


def analyse_loops(path, kinds=("draw", "discard", "mill", "lose", "damage", "bounce", "sac", "dies")):
    """For each stored Spellbook combo, name its self-watchers and its closers by kind."""
    cards = load()
    byname = {}
    for c in cards:
        byname[c["name"]] = c
        for nm in c["name"].split(" // "):
            byname.setdefault(nm, c)
    W = defaultdict(list)
    for w in watchers(cards):
        if w["kind"] in kinds:
            W[w["card"]["name"]].append(w)
    you_rx = {
        "draw": r"(?:^|\. |, )(?:you )?draws? (?:a|two|three|that many|x|\w+) cards?|you draw",
        "discard": r"\bdiscard (?:a|two|that many|x|\w+) cards?|you discard",
        "mill": r"\bmill (?:a|two|three|that many|x|\w+) cards?|you mill",
        "lose": r"you lose (?:\d|x|that much|life)|pay (?:\d+|x) life",
        "damage": r"deals? (?:\d+|x|that much) damage to (?:you|each player)",
    }
    out = []
    for line in open(path):
        r = json.loads(line)
        ws, cs = [], []
        for nm in r["cards"]:
            c = byname.get(nm) or byname.get(nm.split(" // ")[0])
            if not c:
                continue
            for w in W.get(c["name"], []):
                if w["side"] == "self":
                    ws.append((nm, w["kind"]))
            for a in abilities(c["_text"]):
                for k in kinds:
                    if k in FORCE and re.search(FORCE[k], a, re.I):
                        cs.append((nm, k, "T"))
                    elif k in you_rx and re.search(you_rx[k], a, re.I):
                        cs.append((nm, k, "Y"))
        out.append((r, ws, sorted(set(cs))))
    return out


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "analyse":
    pass
