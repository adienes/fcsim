"""Every Commander-legal card that can be one half of a legal two-commander pair, grouped by pairing rule.

usage:
  python3 -I pairs.py list [group]        # one line per card: group, colours, cost, name, tags
  python3 -I pairs.py text [group]        # full oracle text, for reading
  python3 -I pairs.py join TAG_A TAG_B    # legal pairs where one card has TAG_A and the other TAG_B
  python3 -I pairs.py count               # how many legal pairs each rule allows

Groups: P (plain Partner), PW (Partner with <name>), FF/CS/SV/FS (Partner—Friends forever,
Character select, Survivors, Father & son), CB (Choose a Background), BG (Background),
DC (Doctor's companion), DR (Time Lord Doctor with no other creature types).
"""
import gzip, json, re, sys, itertools
from pathlib import Path

DATA = Path(__file__).resolve().parents[3] / "data/scryfall/oracle-cards.jsonl.gz"


def text_of(c):
    if c.get("oracle_text"):
        return c["oracle_text"]
    return " // ".join(f.get("oracle_text", "") for f in c.get("card_faces", []))


def cost_of(c):
    if c.get("mana_cost") is not None and "card_faces" not in c:
        return c.get("mana_cost", "")
    return c.get("mana_cost") or " // ".join(f.get("mana_cost", "") for f in c.get("card_faces", []))


SUB = {"Friends forever": "FF", "Character select": "CS", "Survivors": "SV", "Father & son": "FS",
       "King and Queen": "KQ"}

# Tags: what a card makes (+) and uses (-). Generous on purpose; every hit is read.
TAGS = {
    "untap+": r"\buntap (?:another |target |up to |all |each |it|that|those|this)",
    "untap-": r"\{Q\}|becomes untapped|whenever .* untaps",
    "tap-cost": r"\{T\}:|\{T\},",
    "mana+": r"\badd \{|add (?:one|two|three|X|that much|an amount) mana|mana of any|Treasure",
    "mana-x": r"\{X\}",
    "costred+": r"costs? \{\d+\} less|costs? less|without paying|cost \{\d\} less|reduce",
    "cast-trig": r"whenever you cast|whenever a player casts|whenever an opponent casts",
    "spell-copy+": r"copy (?:target|that|it)|copies of",
    "abil-copy": r"copy (?:target )?(?:activated|triggered) ability|triggers an additional time|ability of .* triggers",
    "etb-trig": r"(?:whenever|when) (?:another |a |one or more )?(?:nontoken )?(?:creature|permanent|artifact|enchantment)s? (?:you control )?enters|whenever .* enters",
    "blink+": r"exile (?:another )?(?:target |up to one )?(?:creature|permanent|artifact).*return (?:it|that card|them)|flicker",
    "dies-trig": r"whenever (?:another |a |one or more )?(?:nontoken )?(?:creature|permanent|artifact)s? (?:you control )?(?:dies|die|is put into a graveyard)|whenever .* dies",
    "sac+": r"\bsacrifice (?:another |a |an |two |X )?(?:creature|artifact|permanent|land|token|Food|Clue|Treasure)",
    "token+": r"create[sd]? (?:a|an|one|two|three|X|that many|a number of|\w+) .*token",
    "counter+": r"put (?:a|an|one|two|three|X|that many|\w+) [+\-\w/]*\s?counters? on|proliferate|double the number of",
    "counter-": r"remove (?:a|an|one|two|X|all|\w+) .*counters? from|whenever .* counters? (?:is|are) (?:put|placed)",
    "draw+": r"\bdraws? (?:a|two|three|X|that many|\w+) cards?",
    "draw-trig": r"whenever (?:you|a player|an opponent) draws?",
    "discard": r"\bdiscards?\b",
    "life+": r"gains? (?:\d+|X|that much|life)|lifelink",
    "lifegain-trig": r"whenever you gain life",
    "lifeloss": r"loses? (?:\d+|X|that much|life)|pay \d+ life|pay life",
    "lifeloss-trig": r"whenever (?:an opponent|a player|you) loses? life",
    "damage+": r"deals? (?:\d+|X|that much|damage)",
    "damage-trig": r"whenever .* (?:is dealt|deals) damage",
    "gy-return": r"return .* from (?:your|a) graveyard|from your graveyard to|cast .* from your graveyard|from a graveyard",
    "mill": r"\bmills?\b",
    "bounce": r"return .* to (?:its|their) owner'?s? hand|return .* to your hand",
    "attack-trig": r"whenever .* attacks|extra combat|additional combat",
    "tapped-trig": r"whenever .* becomes tapped|whenever you tap",
    "ability-trig": r"whenever you activate|whenever .* ability",
    "food-clue": r"\bFood\b|\bClue\b|\bBlood\b|\bMap\b|\bTreasure\b|\bGold\b",
    "equip-aura": r"\bequip|\bEquipment\b|\bAura\b",
    "commander-ref": r"commander|command zone",
    "win": r"wins? the game|loses? the game",
}


def load():
    cards = []
    for line in gzip.open(DATA, "rt"):
        c = json.loads(line)
        if c.get("legalities", {}).get("commander") != "legal":
            continue
        t = text_of(c)
        tl = c.get("type_line", "")
        if "Legendary" not in tl:
            continue
        gs = []
        m = re.search(r"Partner—([^(\n]+?) \(", t)
        if m:
            gs.append(SUB.get(m.group(1).strip(), "X:" + m.group(1).strip()))
        if re.search(r"^Partner with ([^(\n]+)", t, re.M):
            gs.append("PW")
        if re.search(r"^Partner(?: \(|$)", t, re.M):
            gs.append("P")
        if "Choose a Background" in t:
            gs.append("CB")
        if "Background" in tl and "Enchantment" in tl:
            gs.append("BG")
        if "Doctor's companion" in t:
            gs.append("DC")
        if re.search(r"Creature — Time Lord Doctor$", tl):
            gs.append("DR")
        if not gs:
            continue
        g = "+".join(gs)
        pw = re.search(r"^Partner with ([^(\n]+?)(?: \(|$)", t, re.M)
        ci = "".join(sorted(c.get("color_identity", []), key="WUBRG".index)) or "C"
        tags = [k for k, rx in TAGS.items() if re.search(rx, t, re.I)]
        cards.append(dict(name=c["name"], group=g, groups=set(gs), pw=pw.group(1).strip() if pw else None, ci=ci,
                          cost=cost_of(c), type=tl, text=t, tags=tags, edhrec=c.get("edhrec_rank"),
                          usd=(c.get("prices") or {}).get("usd")))
    return cards


def legal(a, b):
    if a["name"] == b["name"]:
        return False
    A, B = a["groups"], b["groups"]
    if "PW" in A and "PW" in B and a.get("pw") == b["name"] and b.get("pw") == a["name"]:
        return True
    for g in ("P", "FF", "CS", "SV", "FS"):
        if g in A and g in B:
            return True
    if ("CB" in A and "BG" in B) or ("BG" in A and "CB" in B):
        return True
    if ("DC" in A and "DR" in B) or ("DR" in A and "DC" in B):
        return True
    return False


def pairs(cards):
    for a, b in itertools.combinations(cards, 2):
        if legal(a, b):
            yield a, b


def ci_union(a, b):
    s = set(a["ci"].replace("C", "")) | set(b["ci"].replace("C", ""))
    return "".join(x for x in "WUBRG" if x in s) or "C"


def main():
    cards = load()
    mode = sys.argv[1] if len(sys.argv) > 1 else "list"
    grp = sys.argv[2] if len(sys.argv) > 2 and mode in ("list", "text") else None
    if mode in ("list", "text"):
        for c in sorted(cards, key=lambda c: (c["group"], c["ci"], c["name"])):
            if grp and grp not in c["groups"]:
                continue
            if mode == "list":
                print(f"{c['group']:3} {c['ci']:5} {c['cost']:16} {c['name']:42} {' '.join(c['tags'])}")
            else:
                extra = f" [with {c['pw']}]" if c["pw"] else ""
                print(f"## {c['name']} ({c['group']}{extra}) {c['ci']} {c['cost']} — {c['type']} edhrec={c['edhrec']} ${c['usd']}")
                body = re.sub(r"\s*\((?:You can have|Choose a Background|You can|You may|Partner with)[^)]*\)", "", c["text"])
                print(body.strip())
                print()
    elif mode == "count":
        from collections import Counter
        n = Counter(c["group"] for c in cards)
        print(dict(n))
        k = Counter()
        for a, b in pairs(cards):
            k["-".join(sorted({a["group"], b["group"]}))] += 1
        print(dict(k), sum(k.values()))
    elif mode == "join":
        ta, tb = sys.argv[2], sys.argv[3]
        for a, b in pairs(cards):
            for x, y in ((a, b), (b, a)):
                if ta in x["tags"] and tb in y["tags"]:
                    print(f"{ci_union(x, y):5} {x['name']} [{ta}] + {y['name']} [{tb}]")
                    break


if __name__ == "__main__":
    main()
