"""Tag both sides of the opponent-action seed.

PAYOFFS: abilities that trigger on an opponent's action (or on any player's), with what they
         give back (mana, Treasure, untap, cards, tokens, damage...) and any limit or punisher choice.
FORCERS: abilities that make an opponent (or target player) do that action, with how repeatable
         they are (activated / tap / sorcery / once per turn / triggered / spell / loyalty).

usage: python3 tag.py counts                 # table of actions: payoffs, forcers, by kind
       python3 tag.py payoffs ACTION [-v]    # list payoffs for an action
       python3 tag.py forcers ACTION [-v]    # list forcers for an action
       python3 tag.py join ACTION            # payoffs that pay mana/untap/token x repeatable forcers
"""
import re, sys
from collections import Counter, defaultdict
import sys as _s
from pathlib import Path as _P
_s.path.insert(0, str(_P(__file__).parent))
sys.path.insert(0, __file__.rsplit("/", 3)[0] + "/lib")
from cards import load, abilities

OPP = r"(?:an opponent|opponents?'s?|your opponents|each opponent|target opponent|opponent controls|an opponent controls|another player|a player|any player|each player|that player)"

# Trigger condition: action an opponent (or any player) takes.
ACTIONS = {
    "draw": r"draws? (?:a|one or more|two|three|\w+) cards?|draws? (?:their|his or her) (?:first|second)",
    "cast": r"\bcasts? ",
    "gain": r"gains? life|gains? \d+ or more life",
    "lose": r"loses? life|loses? \d+ or more life|loses? exactly",
    "discard": r"discards?",
    "search": r"search(?:es)? (?:their|his or her|a) library|searches",
    "sacrifice": r"sacrifices?",
    "token": r"creates? (?:a|one or more|\w+)? ?.*tokens?|tokens? .*enters?",
    "enter": r"enters?(?: the battlefield)? under (?:an opponent's|your opponents'|their) control|(?:an opponent|your opponents) controls? enters?|enters? under (?:an opponent|another player)",
    "dies": r"dies|put into (?:an opponent's|a|their) graveyard from the battlefield",
    "mill": r"\bmills?\b|put into (?:an opponent's|a player's) graveyard from (?:their|a) library|from (?:their|a) library",
    "land": r"plays? a land|land enters",
    "activate": r"activates?",
    "attack": r"attacks?",
    "tapmana": r"taps? (?:a|an|one or more) .*for mana",
    "cycle": r"cycles?",
    "shuffle": r"shuffles?",
    "counter_on": r"counters? (?:is|are) (?:put|placed) on",
    "target": r"becomes? the target",
    "untap": r"untaps?",
    "scry": r"scry|surveil",
    "exile": r"exiled|exiles",
    "damage": r"deals? (?:combat )?damage to (?:an opponent|a player|you)|is dealt damage",
}

PAYBACK = {
    "treasure": r"treasure",
    "mana": r"\badd \{|\badd (?:one|two|three|x|that much|an amount)|adds? .*mana",
    "untap": r"\buntap",
    "draw_you": r"(?:you|you may) draw|\bdraw (?:a|two|three|that many|cards)",
    "token_you": r"you create|create (?:a|an|one|two|x|that many|\w+) .*token",
    "counter": r"counters? on",
    "damage": r"deals? (?:\d+|x|that much) damage|loses? (?:\d+|x|that much) life|deals damage",
    "gain_you": r"you gain",
    "copy": r"\bcop(?:y|ies)\b",
    "steal": r"gain control|under your control|you may cast|you may play|exile .* you may",
    "blink": r"return (?:it|that card|them) to the battlefield",
    "cost": r"costs? \{?\d",
}

LIMIT = r"only once each turn|triggers? only|(?:first|second|third) (?:card|spell|time|creature|land)|once each turn|this ability triggers only|each turn,|during your turn|on your turn|during each of your turns"
PUNISH = r"may pay|unless (?:that player|they|he or she|its controller)|that player may|they may"


def trig_split(a):
    """Return (condition, effect) for a triggered ability, else None."""
    m = re.match(r"^(?:Whenever|When|At)\b(.*?),\s*(.*)$", a, re.S)
    if not m:
        return None
    cond, eff = m.group(1), m.group(2)
    # conditions sometimes contain commas ("Whenever a creature an opponent controls dies, ...")
    return cond, eff


def payoffs(cards):
    out = []
    for c in cards:
        for a in abilities(c["_text"]):
            ts = trig_split(a)
            if not ts:
                continue
            cond, eff = ts
            lc = cond.lower()
            who = None
            if re.search(r"an opponent|opponents?'|your opponents|each opponent|opponent controls|another player|not you|you don't control", lc):
                who = "OPP"
            elif re.search(r"a player|any player|each player|a creature (?:dies|enters)|a nontoken creature|a permanent|another creature|a land enters|a token", lc) and not re.search(r"you control|under your control|your graveyard|you cast|you draw|you gain|you lose", lc):
                who = "ANY"
            if not who:
                continue
            acts = [k for k, rx in ACTIONS.items() if re.search(rx, lc)]
            if not acts:
                acts = ["other"]
            le = eff.lower()
            pays = [k for k, rx in PAYBACK.items() if re.search(rx, le)]
            limit = bool(re.search(LIMIT, a.lower()))
            pun = bool(re.search(PUNISH, le))
            out.append(dict(card=c, cond=cond, eff=eff, who=who, acts=acts, pays=pays, limit=limit, pun=pun, ab=a))
    return out


FORCE = {
    "draw": r"(?:target player|target opponent|each player|each opponent|each other player|that player|two target players|any number of target players|target players|you and target (?:opponent|player)|its controller|its owner|defending player|up to \w+ target (?:players|opponents)|chosen player|the chosen player|an opponent|each of them)(?: each)?(?: may)? draws?",
    "gain": r"(?:target player|target opponent|each player|each opponent|its controller|that player|each other player|its owner|defending player|an opponent|chosen player|you and target opponent)(?: each)?(?: may)? gains? (?:\d+|x|that much|life|life equal)",
    "token": r"(?:target opponent|target player|each opponent|each player|its controller|that player|each other player|defending player|an opponent|its owner|chosen opponent|the chosen player)(?: each)?(?: may)? creates?|under (?:target|an|that) opponent's control|\bgift (?:a|an|two|three)\b",
    "donate": r"target (?:opponent|player) gains control|exchange control|an opponent gains control|that player gains control|chosen (?:opponent|player) gains control|each opponent gains control",
    "discard": r"(?:target player|target opponent|each opponent|each player|that player|defending player|chosen player)(?: each)?(?: may)? discards?",
    "search": r"(?:its controller|that player|target player|target opponent|each opponent|each player|its owner|defending player)(?: each)?(?: may)? search(?:es)?",
    "cast": r"(?:target opponent|each opponent|that player|its owner|its controller|an opponent|each player|target player|each other player|chosen player)(?: may)? (?:cast|play)s?\b",
    "sacrifice": r"(?:target player|target opponent|each opponent|each player|that player|defending player|each other player)(?: each)?(?: may)? sacrifices?",
    "mill": r"(?:target player|target opponent|each opponent|each player|that player|defending player|each other player)(?: each)?(?: may)? mills?",
    "lose": r"(?:target player|target opponent|each opponent|each player|that player|defending player|each other player)(?: each)? loses? (?:\d+|x|that much|life)",
    "activate": r"(?:its controller|that player|target opponent) may activate",
}


def kind(c, a):
    tl = c.get("type_line", "")
    m = re.match(r"^([^\"]*?):\s", a)
    if m and not a.startswith(("Whenever", "When", "At ")) and re.search(r"\{|Sacrifice|Pay|Tap|Remove|Discard|Exile|Return|^[+−-]?\d+$|^[+−-]X$|Collect|Forage|Blight", m.group(1)):
        cost = m.group(1)
        if re.match(r"^[+−-]?(\d+|X)$", cost.strip()):
            return "loyalty", cost
        k = "act"
        if "{T}" in cost or "{Q}" in cost:
            k += "+tap"
        if re.search(r"Sacrifice (?:CARDNAME|this)", cost):
            k += "+sacself"
        if re.search(r"only once each turn|only as a sorcery|Activate only during your", a):
            k += "+limit"
        return k, cost
    if a.startswith(("Whenever", "When ", "At ")):
        if re.match(r"^When CARDNAME enters", a) or re.match(r"^When this \w+ enters", a):
            return "etb", ""
        return "trig", ""
    if re.search(r"Instant|Sorcery", tl):
        return "spell", c.get("mana_cost", "")
    return "static", ""


def forcers(cards):
    out = []
    for c in cards:
        for a in abilities(c["_text"]):
            la = a.lower()
            for act, rx in FORCE.items():
                if re.search(rx, la):
                    k, cost = kind(c, a)
                    pun = bool(re.search(r"may|unless", la))
                    out.append(dict(card=c, act=act, kind=k, cost=cost, ab=a, pun=pun))
    return out


def line(c):
    return (f"{c['name']} [{''.join(c.get('color_identity', []))}] {c.get('mana_cost','')} "
            f"edh={c.get('edhrec_rank')} ${(c.get('prices') or {}).get('usd')} {c.get('released_at')}")


def main():
    cards = load()
    cmd = sys.argv[1]
    v = "-v" in sys.argv
    P = payoffs(cards)
    if cmd == "counts":
        F = forcers(cards)
        print(f"{len(cards)} Commander-legal cards")
        pc, pcu, pcm = Counter(), Counter(), Counter()
        for p in P:
            for a in p["acts"]:
                pc[(a, p["who"])] += 1
                if not p["limit"]:
                    pcu[(a, p["who"])] += 1
                    if set(p["pays"]) & {"treasure", "mana", "untap"}:
                        pcm[(a, p["who"])] += 1
        print("\nPAYOFFS (trigger on opponent / any player action): action, who: all / no turn limit / no limit and pays mana-treasure-untap")
        for (a, w), n in sorted(pc.items(), key=lambda x: -x[1]):
            print(f"  {a:12s} {w}: {n:5d} {pcu[(a,w)]:5d} {pcm[(a,w)]:5d}")
        fc = defaultdict(Counter)
        for f in F:
            fc[f["act"]][f["kind"].split("+")[0] + ("+tap" if "+tap" in f["kind"] else "") + ("+limit" if "+limit" in f["kind"] else "")] += 1
        print("\nFORCERS (make target player/opponent do it), by kind")
        for a, cnt in sorted(fc.items(), key=lambda x: -sum(x[1].values())):
            print(f"  {a:10s} {sum(cnt.values()):5d}  " + ", ".join(f"{k} {n}" for k, n in cnt.most_common()))
        return
    act = sys.argv[2]
    if cmd == "payoffs":
        rows = [p for p in P if act in p["acts"]]
        if "--nolimit" in sys.argv:
            rows = [p for p in rows if not p["limit"]]
        if "--pays" in sys.argv:
            want = set(sys.argv[sys.argv.index("--pays") + 1].split(","))
            rows = [p for p in rows if set(p["pays"]) & want]
        rows.sort(key=lambda p: p["card"].get("edhrec_rank") or 99999)
        for p in rows:
            print(f"{p['who']} {'LIMIT ' if p['limit'] else ''}{'PUN ' if p['pun'] else ''}{p['pays']} {line(p['card'])}")
            if v:
                print("    ", p["ab"][:400])
        print(len(rows))
    elif cmd == "forcers":
        F = [f for f in forcers(cards) if f["act"] == act]
        if "--rep" in sys.argv:
            F = [f for f in F if f["kind"].startswith(("act", "trig", "loyalty"))]
        F.sort(key=lambda f: f["card"].get("edhrec_rank") or 99999)
        for f in F:
            print(f"{f['kind']:16s} {f['cost'][:20]:20s} {line(f['card'])}")
            if v:
                print("    ", f["ab"][:400])
        print(len(F))


if __name__ == "__main__":
    main()
