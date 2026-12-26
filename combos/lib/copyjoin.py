"""Join triggered "untap all" / big-mana abilities with copiers of triggered abilities (ambush seed).

A copier that the copied trigger untaps (or whose cost it repays) loops: each copy untaps the copier
and the mana sources, so one trigger on the stack gives unlimited copies. When the trigger fires
only on an opponent's action, the opponent's action is the spark.

usage:
  python3 -I copyjoin.py payoffs [--who OPP|ANY|SELF|all]   triggers whose effect untaps all/each of
                                                            your creatures, nonland permanents,
                                                            artifacts or permanents, or adds 3+ mana
  python3 -I copyjoin.py join [--who OPP|ANY|all]           payoff x copier pairs that close
"""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from ambush import cards, norm_text, TRIG_START, load_counts, who  # noqa: E402

COPIERS = {
    # name: (cost, source restriction, copier's own types that an untap-all must cover)
    "Echo, Perceptive Prodigy": ("{1}", "creature", "creature"),
    "Gogo, Master of Mimicry": ("{2} (X=1)", "any", "creature"),
    "Adric, Mathematical Genius": ("{2}{U}", "any", "creature"),
    "Mister Fantastic": ("{R}{G}{W}{U} (two copies)", "any", "creature"),
    "Weaver of Harmony": ("{G}", "enchantment", "creature enchantment"),
    "Abstruse Archaic": ("{1}", "colorless", "creature"),
    "The Peregrine Dynamo": ("{1}", "legendary", "creature artifact"),
    "Tawnos, Urza's Apprentice": ("{U}{R}", "artifact", "creature"),
    "Strionic Resonator": ("{2}", "any", "artifact"),
    "Lithoform Engine": ("{2}", "any", "artifact"),
}

UNTAP_ALL = re.compile(r"untap (all|each) ([^.]*?)(you control|they control)|untap all permanents|untap (all|each) (creatures?|artifacts?|nonland permanents?|permanents?|lands?)", re.I)
BIGMANA = re.compile(r"add (\{[^}]+\}){3,}|add (three|four|five|six|seven|x) |add that much|add an amount", re.I)


def kind_untapped(eff):
    e = eff.lower()
    m = UNTAP_ALL.search(e)
    if not m:
        return None
    s = m.group(0)
    if "nonland permanent" in s:
        return "nonland"
    if "permanent" in s:
        return "permanent"
    if "artifact" in s:
        return "artifact"
    if "creature" in s:
        return "creature"
    if "land" in s:
        return "land"
    return "other"


def source_ok(restr, c):
    tl = c.get("type_line", "")
    if restr == "any":
        return True
    if restr == "creature":
        return "Creature" in tl
    if restr == "enchantment":
        return "Enchantment" in tl
    if restr == "artifact":
        return "Artifact" in tl
    if restr == "colorless":
        return not c.get("colors") and not any(f.get("colors") for f in c.get("card_faces", []))
    if restr == "legendary":
        return "Legendary" in tl
    return False


def covers(untapped, copier_types):
    if untapped in ("permanent", "nonland"):
        return True
    return any(t in copier_types for t in untapped.split())


def payoffs():
    out = []
    for c in cards():
        t = norm_text(c)
        for m in TRIG_START.finditer(t):
            cl, eff = m.group(1), m.group(2)
            k = kind_untapped(eff)
            mana = bool(BIGMANA.search(eff))
            if not k and not mana:
                continue
            w = who(cl, c) or "SELF"
            out.append(dict(card=c, clause=cl, eff=eff, untap=k, mana=mana, who=w))
    return out


def main():
    mode = sys.argv[1]
    want = sys.argv[sys.argv.index("--who") + 1] if "--who" in sys.argv else "all"
    vc = load_counts()
    P = [p for p in payoffs() if want == "all" or p["who"] == want]
    if mode == "payoffs":
        for p in sorted(P, key=lambda p: vc.get(p["card"]["name"], 0)):
            c = p["card"]
            print(f"[{vc.get(c['name'],0):>4}] {p['who']} untap={p['untap']} mana={p['mana']} {c['name']} "
                  f"[{''.join(c.get('color_identity', []))} {c.get('type_line')}]\n        {p['clause']}, {p['eff'][:240]}")
        print(len(P), file=sys.stderr)
    elif mode == "join":
        for p in sorted(P, key=lambda p: vc.get(p["card"]["name"], 0)):
            c = p["card"]
            for name, (cost, restr, ctypes) in COPIERS.items():
                if not source_ok(restr, c):
                    continue
                closes = p["untap"] and covers(p["untap"], ctypes)
                if closes or p["mana"]:
                    tag = "CLOSES (untaps copier)" if closes else "mana only (copier needs its own untap)"
                    print(f"[{vc.get(c['name'],0):>4}] {p['who']} {c['name']} + [{vc.get(name,0)}] {name} {cost}: {tag}\n"
                          f"        {p['clause']}, {p['eff'][:200]}")


if __name__ == "__main__":
    main()
