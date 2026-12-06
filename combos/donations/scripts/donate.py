"""Donation mirrors: donate effects, self-directed watchers, and the pieces that aim their loop at
the opponent who receives them.

usage:
  python3 -I donate.py donors [-v]            donate effects, sorted by repeatability and cost
  python3 -I donate.py grants [-v]            Auras that grant a "you" ability to the enchanted
                                              creature (or its controller), so they can be put on an
                                              opponent's creature instead of donated
  python3 -I donate.py watchers [KIND] [-v]   self-directed watchers: "whenever you X, <effect>",
                                              with the effect's class (harm to you, resource to you,
                                              resource to each opponent, lose the game)
  python3 -I donate.py losers [-v]            "you lose the game" / "you sacrifice" / "deals damage
                                              to you" text that a donation turns on an opponent
  python3 -I donate.py closers KIND [-v]      your pieces that, when an opponent does KIND, make that
                                              player do something (no choice for them), and
                                              repeatable "target player/opponent does KIND" effects
  python3 -I donate.py join [-v]              donated watcher (X -> Y on its controller) against your
                                              closer (opponent does Y -> that player does X)
  python3 -I donate.py inverse [-v]           inverse donation: opponent-watchers whose mandatory
                                              effect is "you draw / lose life" (donated, your own
                                              deaths, casts or entries make the receiver draw), and
                                              your token makers that fire when an opponent draws
Kinds: draw lose damage gain discard mill sac cast token dies counter tapped land
Spellbook counts come from scratchpad/sb_allcards.jsonl (role-swaps' sb_allcards.py).
"""
import json, re, sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from cards import load, abilities  # noqa: E402

SBALL = Path("/private/tmp/claude-501/s/956531501500/scratchpad/sb_allcards.jsonl")


def sbcounts():
    d = {}
    if SBALL.exists():
        for line in SBALL.open():
            x = json.loads(line)
            d[x["name"]] = x["variantCount"]
            d[x["name"].split(" // ")[0]] = x["variantCount"]
    return d


SB = sbcounts()


def sbn(c):
    return SB.get(c["name"], SB.get(c["name"].split(" // ")[0], 0))


def line(c):
    return (f"{c['name']} [{''.join(c.get('color_identity', []))}] {c.get('mana_cost','')} sb={sbn(c)} "
            f"edh={c.get('edhrec_rank')} ${(c.get('prices') or {}).get('usd')}")


# ---------------------------------------------------------------- donate effects
DONATE = re.compile(
    r"(?:target|chosen|that|an?|each) (?:opponent|player)(?: of your choice)? gains? control"
    r"|exchange control"
    r"|(?:enters?|put (?:it|them|that card|.{0,40}) onto the battlefield) under (?:target|an|that|the chosen|a) (?:opponent|player)'s control"
    r"|under the control of (?:target|an|that|the chosen) (?:opponent|player)"
    r"|(?:target|an?) (?:opponent|player) (?:of your choice )?(?:gets|gains) control"
    r"|gives? control of"
    r"|its owner gains control"
    r"|(?:you|its controller) (?:may )?(?:have|choose) (?:target|an) (?:opponent|player) gain control", re.I)


def ability_kind(c, a):
    tl = c.get("type_line", "")
    m = re.match(r"^([^\"]*?):\s", a)
    if m and not a.startswith(("Whenever", "When", "At ")) and re.search(
            r"\{|Sacrifice|Pay|Tap|Remove|Discard|Exile|Return|^[+−-]?\d+$|^[+−-]X$", m.group(1)):
        cost = m.group(1)
        if re.match(r"^[+−-]?(\d+|X)$", cost.strip()):
            return "loyalty", cost
        k = "act"
        if "{T}" in cost or "{Q}" in cost:
            k += "+tap"
        if re.search(r"Sacrifice (?:CARDNAME|this)", cost):
            k += "+sacself"
        if re.search(r"only once each turn|only as a sorcery|Activate only during your|only any time you could cast a sorcery", a):
            k += "+limit"
        return k, cost
    if a.startswith(("Whenever", "When ", "At ")):
        if re.match(r"^When (?:CARDNAME|this \w+) enters", a):
            return "etb", ""
        if re.match(r"^At the beginning of", a):
            return "upkeep/step", ""
        return "trig", ""
    if re.search(r"Instant|Sorcery", tl):
        return "spell", c.get("mana_cost", "")
    return "static", ""


REP_ORDER = {"act": 0, "act+tap": 1, "trig": 2, "upkeep/step": 3, "loyalty": 4, "act+limit": 5,
             "act+tap+limit": 5, "act+sacself": 6, "act+tap+sacself": 6, "static": 7, "etb": 8, "spell": 9}


def donors(cards):
    out = []
    for c in cards:
        for a in abilities(c["_text"]):
            if not DONATE.search(a):
                continue
            la = a.lower()
            # drop "you gain control" (stealing) unless it is an exchange
            if not re.search(r"opponent|player|its owner|exchange", la):
                continue
            if re.search(r"you gain control", la) and not re.search(r"exchange|opponent gains|player gains|its owner gains", la):
                continue
            k, cost = ability_kind(c, a)
            what = "exchange" if "exchange" in la else "give"
            if re.search(r"gains? control of (?:CARDNAME|this \w+)\b|exchange control of (?:CARDNAME|this)", a):
                what += ":self"
            elif re.search(r"target (?:artifact|creature|permanent|enchantment|land|nonland permanent|\w+ (?:creature|permanent))s?(?: or \w+)*(?: you control)", la):
                what += ":target-yours"
            elif re.search(r"token", la):
                what += ":token"
            out.append(dict(card=c, kind=k, cost=cost, what=what, ab=a))
    return out


# ---------------------------------------------------------------- Auras that grant "you" abilities
def grants(cards):
    out = []
    for c in cards:
        if "Aura" not in c.get("type_line", ""):
            continue
        t = c["_text"]
        if not re.search(r"Enchant (?:creature|permanent|artifact|land|nonland permanent|enchantment|planeswalker)", t):
            continue
        for a in abilities(t):
            # quoted granted abilities and "enchanted creature's controller" effects
            if re.search(r'has "[^"]*\byou(?:r)?\b', a) or re.search(r"enchanted (?:creature|permanent|artifact|land)'s controller", a, re.I):
                out.append(dict(card=c, ab=a))
    return out


# ---------------------------------------------------------------- self-directed watchers
COND = {
    "draw": r"\byou draw",
    "lose": r"\byou lose (?:life|\d|one or more|exactly)",
    "damage": r"deals? (?:combat |noncombat )?damage to you\b|you(?:'re| are) dealt (?:combat |noncombat )?damage|is dealt damage",
    "gain": r"\byou gain (?:life|\d|one or more)",
    "discard": r"\byou discard|discard (?:a|one or more) cards?, |cards? (?:is|are) discarded by you",
    "mill": r"\byou mill|put into your graveyard from your library|leave your library",
    "sac": r"\byou sacrifice",
    "cast": r"\byou cast",
    "token": r"\byou create",
    "dies": r"(?:creature|permanent|artifact|token)s? you control (?:dies|die|is put into a graveyard)|nontoken creature you control dies",
    "counter": r"counters? (?:is|are) put on (?:a permanent|a creature|permanents|creatures)? ?you control",
    "tapped": r"creature you control becomes tapped|\byou tap",
    "land": r"land (?:you control )?enters|\byou play a land|landfall",
    "upkeep": r"beginning of your upkeep|beginning of your draw step|beginning of your end step",
    "attack": r"\byou attack",
    "leave": r"(?:CARDNAME|this \w+) leaves the battlefield|you lose control of",
    "state": r"you have (?:\d+ or more|no|exactly)|there are no cards|you control no",
}

# what the effect does, read as "its controller" once donated
EFF = {
    "LOSEGAME": r"you lose the game",
    "WIN-each-opp": r"you win the game",
    "harm:lose": r"\byou lose (?:\d+|x|that much|half|life)|deals? (?:\d+|x|that much) damage to you\b|pay (?:\d+|x) life",
    "harm:sac": r"\byou sacrifice|sacrifice (?:a|that many|an?|x|\w+) (?:\w+ )?(?:permanents?|creatures?|lands?|artifacts?)",
    "harm:discard": r"\byou discard|discard (?:a|that many|two|x|your hand)",
    "harm:mill": r"\byou mill|\bmill (?:a|\d|that many|x|two|three)",
    "harm:exile-own": r"exile (?:a|that many|\w+) (?:permanents?|cards?) you (?:control|own)|exile your",
    "res:draw": r"\b(?:you )?(?:may )?draw (?:a|that many|two|three|x|\w+) cards?",
    "res:gain": r"\byou gain",
    "res:token": r"\bcreate",
    "res:mana": r"\badd \{|\badd (?:one|two|x|that much)",
    "res:counter": r"put (?:a|an|that many|x|\w+) .*counters? on",
    "res:untap": r"\buntap",
    "opp:lose": r"(?:each|target) opponent loses|deals? (?:\d+|x|that much) damage to (?:each|target) opponent|to any target",
    "opp:gift": r"(?:each|target) opponent (?:draws|creates|gains|may draw|puts|adds)",
}


def trig(a):
    m = re.match(r"^(?:Whenever|When|At)\b(.*?),\s*(.*)$", a, re.S)
    return (m.group(1), m.group(2)) if m else None


def self_watchers(cards):
    out = []
    for c in cards:
        for a in abilities(c["_text"]):
            t = trig(a)
            if not t:
                continue
            cond, eff = t
            lc = cond.lower()
            if re.search(r"opponent|another player|each player|a player|any player|target player|that player", lc):
                continue  # not self-directed
            kinds = [k for k, rx in COND.items() if re.search(rx, lc)]
            if not kinds:
                continue
            le = eff.lower()
            effs = [k for k, rx in EFF.items() if re.search(rx, le)]
            if not effs:
                continue
            lim = bool(re.search(r"only once each turn|first time|second (?:card|time|spell)|this ability triggers only|each turn", a.lower()))
            may = bool(re.search(r"\byou may\b", le))
            out.append(dict(card=c, kinds=kinds, effs=effs, cond=cond, eff=eff, ab=a, limit=lim, may=may))
    return out


LOSER = re.compile(r"you lose the game|you can't win|you sacrifice|deals? \d+ damage to you|you lose \d+ life|"
                   r"at the beginning of your upkeep, (?:you lose|sacrifice|CARDNAME deals)|your life total becomes|"
                   r"you skip|you can't (?:cast|draw|gain|untap|play)|lands you control don't untap|you get an emblem", re.I)


# ---------------------------------------------------------------- your closers
# trigger on an opponent (or any player) doing KIND, and the effect hits that player
OPP_COND = {
    "draw": r"(?:an opponent|a player|each opponent|another player|any player|target opponent|enchanted player)s? draws?",
    "lose": r"(?:an opponent|a player|enchanted player|another player|opponents?) loses? (?:life|\d|one or more)",
    "damage": r"deals? (?:combat |noncombat )?damage to (?:an opponent|a player|that player|one or more (?:of your )?opponents|each opponent)|(?:opponent|player) is dealt damage|is dealt damage",
    "gain": r"(?:an opponent|a player|enchanted player|another player|opponents?) gains? life",
    "discard": r"(?:an opponent|a player|enchanted player|another player|opponents?) discards?",
    "mill": r"(?:an opponent|a player|opponents?)s? mills?|into (?:an opponent's|a player's|a) graveyard from (?:their|a|anywhere)|opponent's library",
    "sac": r"(?:an opponent|a player|enchanted player|another player|opponents?) sacrifices?",
    "cast": r"(?:an opponent|a player|enchanted player|another player|opponents?) casts?",
    "token": r"(?:an opponent|a player|opponents?) creates?|token .*enters under (?:an opponent|their)",
    "dies": r"(?:creature|permanent)s? (?:an opponent controls|your opponents control|you don't control) (?:dies|die)|a creature dies|another creature dies|a nontoken creature dies",
    "tapped": r"opponent controls becomes tapped|opponent taps|a player taps|enchanted .* becomes tapped",
    "land": r"opponent controls enters|opponent plays a land|a player plays a land|land enters",
    "counter": r"counters? (?:is|are) put on .*(?:an opponent controls|you don't control)",
}
HIT = {
    "draw": r"(?:that player|they|target player|target opponent|its controller|enchanted player|each player|each opponent)(?: each)? draws?",
    "lose": r"(?:that player|they|target player|target opponent|its controller|enchanted player|each player|each opponent|that creature's controller)(?: each)? loses? (?:\d+|x|that much|life|half)|deals? (?:\d+|x|that much|1) damage to (?:that player|any target|target player|target opponent|each opponent|each player|its controller|them)",
    "damage": r"deals? (?:\d+|x|that much|1) damage to (?:that player|any target|target player|target opponent|each opponent|each player|its controller|them)",
    "gain": r"(?:that player|they|target player|its controller|enchanted player|each player)(?: each)? gains? (?:\d+|x|that much|life)",
    "discard": r"(?:that player|they|target player|target opponent|enchanted player|each player|each opponent)(?: each)? discards?",
    "mill": r"(?:that player|they|target player|target opponent|enchanted player|each player|each opponent)(?: each)? mills?",
    "sac": r"(?:that player|they|target player|target opponent|enchanted player|each player|each opponent)(?: each)? sacrifices?",
    "token": r"(?:that player|they|target player|target opponent|its controller|each opponent|each player)(?: each)? creates?",
    "cast": r"(?:that player|they) casts?",
    "counter": r"put .* counters? on (?:target|that|each) (?:creature|permanent)",
}


def closers(cards, kind):
    """Your pieces that make a player of your choosing (or the triggering opponent) do KIND."""
    out = []
    hit = re.compile(HIT[kind], re.I)
    for c in cards:
        for a in abilities(c["_text"]):
            la = a.lower()
            if not hit.search(la):
                continue
            k, cost = ability_kind(c, a)
            if k == "spell":
                continue
            t = trig(a)
            cond_kinds = []
            if t:
                lc = t[0].lower()
                cond_kinds = [q for q, rx in OPP_COND.items() if re.search(rx, lc)]
            pun = bool(re.search(r"\bmay\b|unless", la))
            out.append(dict(card=c, kind=k, cost=cost, ab=a, pun=pun, conds=cond_kinds))
    return out


# map a watcher's effect class to the KIND the opponent then does
EFF2KIND = {"harm:lose": "lose", "res:draw": "draw", "res:gain": "gain", "harm:discard": "discard",
            "harm:mill": "mill", "harm:sac": "sac", "res:token": "token", "res:counter": "counter"}


def main():
    cards = load()
    cmd = sys.argv[1]
    v = "-v" in sys.argv
    if cmd == "donors":
        D = donors(cards)
        D.sort(key=lambda d: (REP_ORDER.get(d["kind"], 9), d["card"].get("edhrec_rank") or 99999))
        seen = Counter()
        for d in D:
            seen[d["kind"]] += 1
            print(f"{d['kind']:16s} {d['what']:20s} {d['cost'][:22]:22s} {line(d['card'])}")
            if v:
                print("     ", d["ab"][:420])
        print(len(D), "abilities on", len({d['card']['name'] for d in D}), "cards;", dict(seen))
    elif cmd == "grants":
        G = grants(cards)
        G.sort(key=lambda g: g["card"].get("edhrec_rank") or 99999)
        for g in G:
            print(line(g["card"]))
            if v:
                print("     ", g["ab"][:420])
        print(len(G))
    elif cmd == "watchers":
        k = sys.argv[2] if len(sys.argv) > 2 and not sys.argv[2].startswith("-") else None
        W = [w for w in self_watchers(cards) if k is None or k in w["kinds"]]
        W.sort(key=lambda w: (",".join(w["kinds"]), -sbn(w["card"])))
        for w in W:
            print(f"{','.join(w['kinds']):12s} {'LIM ' if w['limit'] else ''}{'MAY ' if w['may'] else ''}{','.join(w['effs']):28s} {line(w['card'])}")
            if v:
                print("     ", w["ab"][:420])
        cnt = Counter(k for w in W for k in w["kinds"])
        print(len(W), "abilities on", len({w['card']['name'] for w in W}), "cards;", dict(cnt))
    elif cmd == "losers":
        n = 0
        rows = []
        for c in cards:
            for a in abilities(c["_text"]):
                if LOSER.search(a):
                    rows.append((c, a))
        rows.sort(key=lambda r: r[0].get("edhrec_rank") or 99999)
        for c, a in rows:
            print(line(c))
            if v:
                print("     ", a[:420])
        print(len(rows))
    elif cmd == "closers":
        k = sys.argv[2]
        F = closers(cards, k)
        F.sort(key=lambda f: (f["kind"], -sbn(f["card"])))
        for f in F:
            print(f"{f['kind']:16s} {f['cost'][:18]:18s} {'MAY ' if f['pun'] else ''}{','.join(f['conds']):14s} {line(f['card'])}")
            if v:
                print("     ", f["ab"][:420])
        print(len(F))
    elif cmd == "join":
        W = [w for w in self_watchers(cards) if not w["limit"] and not w["may"]]
        C = {k: [f for f in closers(cards, k) if not f["pun"]] for k in HIT}
        rows = []
        for w in W:
            for e in w["effs"]:
                y = EFF2KIND.get(e)
                if not y:
                    continue
                for x in w["kinds"]:
                    if x not in HIT:
                        continue
                    # closer: triggers when an opponent does Y and makes that player do X
                    for f in C[x]:
                        if y in f["conds"]:
                            rows.append((w, x, y, f))
        rows.sort(key=lambda r: (max(sbn(r[0]["card"]), sbn(r[3]["card"])), r[0]["card"]["name"]))
        for w, x, y, f in rows:
            print(f"W[{x}->{y}] {line(w['card'])}  ||  P[{y}->{x}] {line(f['card'])}")
            if v:
                print("     W:", w["ab"][:300])
                print("     P:", f["ab"][:300])
        print(len(rows), "pairs")

    elif cmd == "inverse":
        # the receiver's "you" effect, triggered by what its opponents (you) do
        INV = re.compile(r"whenever [^.]{0,80}(?:an opponent|another player|other players?|owned by another|"
                         r"your opponents control|a player other than you)[^.]{0,90}, (?:you )?(?:draw|you draw|"
                         r"you lose \d+ life)", re.I)
        MAKER = re.compile(r"whenever (?:an opponent|a player|each opponent|another player|one or more "
                           r"opponents)[^.]{0,30} draws? [^.]{0,80}(?:create|amass|incubate|populate|"
                           r"investigate)", re.I)
        for title, rx in (("inverse watchers", INV), ("token makers on opponent draw", MAKER)):
            rows = [(c, a) for c in cards for a in abilities(c["_text"]) if rx.search(a)
                    and not re.search(r"\bmay\b|unless|only once each turn|draws? their (?:first|second)", a, re.I)]
            rows.sort(key=lambda r: sbn(r[0]))
            print(f"== {title}: {len(rows)}")
            for c, a in rows:
                print("  ", line(c))
                if v:
                    print("       ", a[:300])


if __name__ == "__main__":
    main()
