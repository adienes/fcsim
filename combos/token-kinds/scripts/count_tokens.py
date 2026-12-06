"""Tag every Commander-legal card as making, sacrificing or triggering on each noncreature token kind.

usage: uv run python combos/token-kinds/scripts/count_tokens.py            # counts table
       uv run python combos/token-kinds/scripts/count_tokens.py KIND ROLE  # names, e.g. Food sac
       uv run python combos/token-kinds/scripts/count_tokens.py bridge [CLASS]
ROLE is make, sac, trig or other. Tagging is generous on purpose: every hit gets read.
"""
import gzip, json, re, sys, collections

PATH = "data/scryfall/oracle-cards.jsonl.gz"

ROLES = ["Wicked", "Cursed", "Monster", "Sorcerer", "Royal", "Young Hero", "Virtuous"]
KINDS = {
    "Food": r"Foods?", "Clue": r"Clues?", "Blood": r"Blood", "Map": r"Maps?", "Junk": r"Junk",
    "Powerstone": r"Powerstones?", "Incubator": r"Incubators?", "Lander": r"Landers?",
    "Gold": r"Gold", "Shard": r"Shards?", "Mutagen": r"Mutagens?", "Heartwood": r"Heartwoods?",
    "Vibranium": r"Vibranium", "Role": r"Roles?", "Treasure": r"Treasures?",
}
EXTRA_MAKE = {"Clue": r"\binvestigates?\b", "Incubator": r"\bincubates?\b",
              "Role": r"(%s) Role" % "|".join(ROLES), "Map": r"Map token"}

BRIDGES = {
    "token_replace": r"(would create one or more tokens|would create (a|one or more) .*token|twice that many|create one of each|additional .* token|tokens? would be created)",
    "artifact_token_enter": r"whenever (one or more |an? )?(nontoken )?artifact tokens? (you control )?enters?|whenever (one or more |a )?tokens? (you control )?enters?|whenever you create (a|one or more) (artifact )?tokens?",
    "artifact_enter": r"whenever (one or more |an |another )?(other )?artifacts? (you control )?enters?",
    "sac_artifact_trigger": r"whenever you sacrifice (an?|one or more|another) (artifact|permanent|nonland permanent|token)",
    "artifact_leave": r"whenever (an?|one or more|another) (artifact|token|nonland permanent)s?( tokens?)? (you control )?(is put into a graveyard|leaves|leave|dies)",
    "sac_artifact_cost": r"sacrifice (an?|another|two|three|X|one or more) (other )?(untapped )?(artifact|token|noncreature|nonland|permanent)",
    "token_copy": r"(create a token that's a copy of (target|another|an?) (artifact|permanent|noncreature|nonland|token)|copy of target (artifact|token))",
    "artifact_token_untap": r"untap (target|each|all|another) (artifact|token|permanent|nonland)",
    "token_mana": r"(tokens? you control (have|has) .*\{T\}: Add|artifacts? you control (have|has) .*\{T\}: Add)",
}


def text(c):
    t = c.get("oracle_text")
    if t is None:
        t = "\n".join(f.get("oracle_text", "") for f in c.get("card_faces", []))
    return t


def cards():
    with gzip.open(PATH, "rt") as f:
        for line in f:
            c = json.loads(line)
            if c.get("legalities", {}).get("commander") != "legal":
                continue
            yield c


def tag(c):
    t = text(c)
    out = {}
    for k, pat in KINDS.items():
        kw = re.compile(r"\b%s\b" % pat)
        if not kw.search(t) and not (k in EXTRA_MAKE and re.search(EXTRA_MAKE[k], t)):
            continue
        roles = set()
        for sent in re.split(r"(?<=[.:])\s|\n", t):
            if not (kw.search(sent) or (k in EXTRA_MAKE and re.search(EXTRA_MAKE[k], sent))):
                continue
            if re.search(r"\bcreates?\b", sent) and (re.search(r"\b%s tokens?" % pat, sent) or k in EXTRA_MAKE and re.search(EXTRA_MAKE[k], sent)):
                roles.add("make")
            elif k in EXTRA_MAKE and re.search(EXTRA_MAKE[k], sent) and not re.search(r"\bwhenever\b", sent, re.I):
                roles.add("make")
            if re.search(r"[Ss]acrifice (a|an|one|two|three|four|five|X|any number of|another|that) ([a-z]+ )?%s\b" % pat, sent) or re.search(r"[Ss]acrifice .{0,40}\b%s\b" % pat, sent) and re.search(r":", sent):
                roles.add("sac")
            m = re.search(r"\b(whenever|when|if)\b([^,]*)", sent, re.I)
            if m and (kw.search(m.group(2)) or k in EXTRA_MAKE and re.search(EXTRA_MAKE[k], m.group(2))):
                roles.add("trig")
            if re.search(r"\bwhenever you (investigate|incubate)", sent, re.I) and k in EXTRA_MAKE:
                roles.add("trig")
        if not roles:
            roles.add("other")
        out[k] = roles
    return out


def main():
    args = sys.argv[1:]
    if args and args[0] == "bridge":
        want = args[1] if len(args) > 1 else None
        counts = collections.Counter()
        for c in cards():
            t = text(c)
            for b, pat in BRIDGES.items():
                if re.search(pat, t, re.I):
                    counts[b] += 1
                    if want == b:
                        print(f"{c['name']} [{''.join(c['color_identity'])}] mv{c.get('cmc')} edh{c.get('edhrec_rank')}")
        if not want:
            for b, n in counts.most_common():
                print(f"{n:5d} {b}")
        return
    if args:
        kind, role = args[0], args[1]
        for c in cards():
            r = tag(c).get(kind)
            if r and role in r:
                print(f"{c['name']} [{''.join(c['color_identity'])}] mv{c.get('cmc')} edh{c.get('edhrec_rank')} {sorted(r)}")
        return
    table = collections.defaultdict(collections.Counter)
    for c in cards():
        for k, roles in tag(c).items():
            table[k]["any"] += 1
            for r in roles:
                table[k][r] += 1
    print(f"{'kind':12s} {'any':>5s} {'make':>5s} {'sac':>5s} {'trig':>5s} {'other':>5s}")
    for k in KINDS:
        r = table[k]
        print(f"{k:12s} {r['any']:5d} {r['make']:5d} {r['sac']:5d} {r['trig']:5d} {r['other']:5d}")


if __name__ == "__main__":
    main()
