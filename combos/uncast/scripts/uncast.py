"""Tag permanents whose values collapse (or grow) when they enter without being cast, and the
engines that return a dying permanent, for the "uncast" seed (round 8).

usage:
  python3 -I uncast.py counts
  python3 -I uncast.py list TAG [TAG ...] [--any] [--ci WUBRG] [--vcmax N] [--t0] [--full]
      TAG is a collapse tag (spent, xcost, xtext, sunburst, converge, ifcast, kicked, colorspent,
      squad, multikick, foreach_spent, mockingbird), a reverse tag (notcast, fromgy, rev_kw), or an
      engine tag (persist_kw, undying_kw, grant_persist, grant_undying, dies_return, earthbend,
      land_gy_return, landfall_return, etb_reanimate, dies_reanimate, ctr_suppress, gy_self_return).
      --t0 keeps creatures whose printed toughness is 0 (they die on entering if the counters collapse).
  python3 -I uncast.py die0 [--ci WUBRG] [--vcmax N]
      creatures that are 0/0 (printed toughness 0) and whose entering counters depend on casting
      (X, sunburst, converge, mana spent, kicker), so they die on entering when not cast;
      also 0-toughness creatures with counters that do not depend on casting (modular, graft,
      fixed "enters with N"), labelled as such.

Text: every face's oracle text, reminder text dropped, the card's own name replaced by ~.
Counts are Spellbook variantCount from sb_allcards.jsonl (role-swaps' dump; missing = 0 combos).
"""
import gzip, json, re, sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data/scryfall/oracle-cards.jsonl.gz"
COUNTS = Path("/private/tmp/claude-501/s/956531501500/scratchpad/sb_allcards.jsonl")

PERM = re.compile(r"Creature|Artifact|Enchantment|Planeswalker|Battle|Land", re.I)

COLLAPSE = {
    "spent": r"mana spent to cast (it|~|him|her|them|this|that creature)\b|amount of mana spent to cast (it|~|him|her)\b",
    "foreach_spent": r"for each (mana|\{[WUBRGC]\}) spent to cast (it|~)",
    "colorspent": r"(color|colour)s? of mana (were |was )?spent to cast (it|~)|if \{[WUBRGC]\}(\{[WUBRGC]\})* was spent to cast (it|~)|if (at least )?\w+ mana (of|was spent)|was spent to cast (it|~)",
    "xtext": r"enters with (twice )?X\b|with X [+-]1/[+-]1 counters|X (\+1/\+1 |-1/-1 |charge |loyalty |\w+ )?counters? on (it|~)|where X is the amount",
    "sunburst": r"\bsunburst\b",
    "converge": r"\bconverge\b",
    "ifcast": r"if you cast (it|~|this|them|that spell)\b|if (it|~) was cast\b|unless you cast (it|~)|if you cast ~ from|if (it|~) was cast from|if ~ was cast",
    "kicked": r"if (it|~) was kicked|for each time (it|~) was kicked|if (it|~)'s kicker|was bargained|evidence was collected|gift was promised|offspring cost was paid|if (it|~) was (blitzed|dashed|evoked|foretold|sneaked|warped|plotted|bestowed|disturbed|surged|emerged|prototyped|cleaved|harmonized)|if its \w+ cost was paid|if (its|~'s) (\w+ )?cost was paid",
    "squad": r"\bsquad\b|for each time (its|~'s) \w+ cost was paid|replicate",
    "multikick": r"\bmultikicker\b",
    "mockingbird": r"mana value less than or equal to the amount of mana spent",
}
REVERSE = {
    "notcast": r"if (it|~) (wasn't|was not) cast|if you didn't cast (it|~)|unless (it|~) was cast|didn't cast it from|if (it|~) wasn't cast|if you didn't cast",
    "fromgy": r"if (it|~) entered from (a|your|any) graveyard|entered the battlefield from (a|your) graveyard|if it was returned|if (it|~) entered from exile|enters? from (a|your) graveyard,|if ~ entered from",
    "rev_kw": r"\b(unearth|encore|escapes with|disturb|embalm|eternalize|blitz)\b",
}
ENGINE = {
    "persist_kw": r"(^|\n)persist\b",
    "undying_kw": r"(^|\n)undying\b",
    "grant_persist": r"(have|has|gains?|gain) persist|with persist",
    "grant_undying": r"(have|has|gains?|gain) undying|with undying",
    "dies_return": r"(dies|is put into (a|your) graveyard from the battlefield)[^.]{0,80}, return (it|that card|~|that creature|those cards)[^.]{0,40} to the battlefield",
    "earthbend": r"\bearthbend\b",
    "land_gy_return": r"land[^.]{0,40}(is put into (a|your) graveyard from the battlefield|dies)[^.]{0,80}return",
    "landfall_return": r"(landfall|whenever a land (you control )?enters)[^.]{0,80}return ~ from your graveyard",
    "gy_self_return": r"return ~ from your graveyard to the battlefield",
    "etb_reanimate": r"when(ever)? ~ enters[^.]{0,80}return (up to \w+ )?(another )?target (\w+ )?(creature|permanent|artifact|nonland permanent|artifact or creature)[^.]{0,30} cards?[^.]{0,60}from your graveyard to the battlefield",
    "dies_reanimate": r"when(ever)? ~ (dies|leaves the battlefield)[^.]{0,80}return (up to \w+ )?(another )?target[^.]{0,80}from your graveyard to the battlefield",
    "ctr_suppress": r"counters can't be put|can't have counters put|-1/-1 counters? (would be put|can't)|if one or more -1/-1 counters would be put|that many minus one|prevent .* -1/-1",
}


def text(c):
    fs = c.get("card_faces") or [c]
    t = "\n".join(f.get("oracle_text", "") for f in fs)
    t = re.sub(r"\([^)]*\)", "", t)
    for n in sorted({c["name"], *c["name"].split(" // "), c["name"].split(",")[0]}, key=len, reverse=True):
        if len(n) > 2:
            t = t.replace(n, "~")
    t = re.sub(r"\bthis (creature|artifact|enchantment|permanent|land|card|vehicle|spacecraft|equipment|aura|saga|class|room)\b",
               "~", t, flags=re.I)
    return t


def toughness(c):
    fs = c.get("card_faces") or [c]
    return fs[0].get("toughness") if fs else c.get("toughness")


def load():
    vc = {}
    if COUNTS.exists():
        for line in COUNTS.open():
            d = json.loads(line)
            vc[d["name"]] = d["variantCount"]
    out = []
    for line in gzip.open(DATA, "rt"):
        c = json.loads(line)
        if c.get("legalities", {}).get("commander") != "legal":
            continue
        if c.get("layout") in ("token", "art_series", "emblem", "double_faced_token"):
            continue
        t = text(c)
        tags = set()
        tl = c.get("type_line", "")
        perm = bool(PERM.search(tl.split("//")[0]))
        for k, p in {**COLLAPSE, **REVERSE}.items():
            if perm and re.search(p, t, re.I):
                tags.add(k)
        if perm and "{X}" in (c.get("mana_cost") or ""):
            tags.add("xcost")
        for k, p in ENGINE.items():
            if re.search(p, t, re.I):
                tags.add(k)
        c["_t"], c["_tags"] = t, tags
        c["_vc"] = vc.get(c["name"], vc.get(c["name"].split(" // ")[0], 0))
        out.append(c)
    return out


def arg(name, default=None, cast=str):
    if name in sys.argv:
        return cast(sys.argv[sys.argv.index(name) + 1])
    return default


def show(c, full=False):
    gc = " GC" if c.get("game_changer") else ""
    price = (c.get("prices") or {}).get("usd")
    fs = c.get("card_faces") or [c]
    pt = f" {fs[0].get('power')}/{fs[0].get('toughness')}" if fs[0].get("toughness") is not None else ""
    t = c["_t"].replace("\n", " / ")
    if not full and len(t) > 420:
        t = t[:420] + "…"
    print(f"{c.get('edhrec_rank') or 99999:>6} {c['name']} [{''.join(c.get('color_identity', []))} "
          f"{c.get('mana_cost', '')} vc={c['_vc']} ${price}{gc}] {c.get('type_line', '')}{pt} "
          f"<{','.join(sorted(c['_tags']))}> :: {t}")


def keep(c):
    ci = arg("--ci")
    if ci is not None and not set(c.get("color_identity", [])) <= set(ci.upper()):
        return False
    if c["_vc"] > arg("--vcmax", 10**9, int):
        return False
    if "--t0" in sys.argv and toughness(c) != "0":
        return False
    return True


DEP = re.compile(r"enters with (twice )?X|with X [+]1/[+]1|sunburst|converge|mana spent|was spent|kick|"
                 r"for each (mana|color)|X [+]1/[+]1 counters|where X is", re.I)


def main():
    cards = load()
    mode = sys.argv[1]
    if mode == "counts":
        cnt = Counter(t for c in cards for t in c["_tags"])
        for k in list(COLLAPSE) + ["xcost"] + list(REVERSE) + list(ENGINE):
            print(f"{k:16} {cnt.get(k, 0)}")
        t0 = [c for c in cards if toughness(c) == "0" and "Creature" in c.get("type_line", "")]
        print(f"printed toughness 0 creatures: {len(t0)}")
    elif mode == "list":
        tags = [a for a in sys.argv[2:] if not a.startswith("--") and not re.match(r"^\d+$|^[WUBRGC]+$", a)]
        anym = "--any" in sys.argv
        rows = [c for c in cards if keep(c) and
                ((any(t in c["_tags"] for t in tags)) if anym else all(t in c["_tags"] for t in tags))]
        rows.sort(key=lambda c: c.get("edhrec_rank") or 99999)
        for c in rows:
            show(c, "--full" in sys.argv)
        print(f"({len(rows)} cards)")
    elif mode == "die0":
        rows = [c for c in cards if keep(c) and toughness(c) == "0" and "Creature" in c.get("type_line", "")]
        rows.sort(key=lambda c: c.get("edhrec_rank") or 99999)
        dep = [c for c in rows if DEP.search(c["_t"]) or "xcost" in c["_tags"]]
        rest = [c for c in rows if c not in dep]
        print("== toughness 0, entering counters depend on casting (die on entering when not cast)")
        for c in dep:
            show(c, "--full" in sys.argv)
        print(f"({len(dep)} cards)\n== toughness 0, other")
        for c in rest:
            show(c, "--full" in sys.argv)
        print(f"({len(rest)} cards)")


if __name__ == "__main__":
    main()
