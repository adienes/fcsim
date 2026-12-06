"""Map the gaps: Spellbook's most popular combos per colour identity and result.

usage: python3 gap_map.py fetch [CACHE_DIR] [--two]  # query Spellbook, one request at a time, 2.5 s apart;
                                                 # --two: two-card combos only
       python3 gap_map.py show  [CACHE_DIR] [N]  # print the top N per identity and result from the cache

Each query is `ci:<identity> result=<feature>` (exact feature name) or `result:<prefix>` (contains),
ordered by popularity. Pieces' mana value and Game Changer status come from the local Scryfall data.
"""
import gzip, json, os, sys, time, urllib.error, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
DATA = os.path.join(ROOT, "data", "scryfall", "oracle-cards.jsonl.gz")
API = "https://backend.commanderspellbook.com/variants/"

MONO = ["w", "u", "b", "r", "g"]
PAIRS = ["wu", "ub", "br", "rg", "gw", "wb", "ur", "bg", "rw", "gu"]
COLOURNAME = {"w": "white", "u": "blue", "b": "black", "r": "red", "g": "green"}

# result key -> list of (query operator, feature) ; rows are filtered afterwards by ACCEPT
RESULTS = {
    "mana": [("=", "Infinite colored mana")],  # plus Infinite <colour> mana, added per identity
    "damage": [(":", "Infinite damage"), (":", "Infinite lifeloss")],
    "tokens": [(":", "Infinite creature tokens")],
    "draw": [("=", "Infinite card draw")],
}
ACCEPT = {
    "mana": lambda f: f == "Infinite colored mana" or (f.startswith("Infinite ") and f.endswith(" mana")
                                                       and f.split()[1] in COLOURNAME.values()),
    "damage": lambda f: f in ("Infinite damage", "Infinite lifeloss", "Infinite damage to most opponents",
                              "Infinite lifeloss for any number of opponents"),
    "tokens": lambda f: f in ("Infinite creature tokens", "Infinite creature tokens with haste",
                              "Infinite creature tokens that are infinitely large",
                              "Infinite creature tokens that are infinitely powerful"),
    "draw": lambda f: f == "Infinite card draw",
}


def get(url):
    for attempt in range(6):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "combo-research-script"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            print("  429, waiting 60 s", file=sys.stderr)
            time.sleep(60)
    raise SystemExit("rate limited too long")


def queries(ident, suffix=""):
    """suffix " cards=2" asks for two-card combos only (Spellbook counts templates as cards)."""
    out = []
    for key, qs in RESULTS.items():
        for op, feat in qs:
            out.append((key, f'ci:{ident} result{op}"{feat}"{suffix}'))
        if key == "mana":
            for c in ident:
                out.append((key, f'ci:{ident} result="Infinite {COLOURNAME[c]} mana"{suffix}'))
    return out


SUFFIX = " cards=2" if "--two" in sys.argv else ""


def fetch(cache):
    os.makedirs(cache, exist_ok=True)
    for ident in MONO + PAIRS:
        for key, q in queries(ident, SUFFIX):
            fn = os.path.join(cache, urllib.parse.quote(q, safe="") + ".json")
            if os.path.exists(fn):
                continue
            url = API + "?" + urllib.parse.urlencode({"q": q, "ordering": "-popularity", "limit": 50 if SUFFIX else 25})
            d = get(url)
            json.dump(d, open(fn, "w"))
            print(f"{q}: {len(d.get('results', []))}", file=sys.stderr)
            time.sleep(2.5)


def load_cards():
    cards = {}
    with gzip.open(DATA, "rt") as f:
        for line in f:
            c = json.loads(line)
            cards[c["name"]] = c
            if " // " in c["name"]:
                cards[c["name"].split(" // ")[0]] = c
    return cards


def show(cache, n):
    cards = load_cards()
    for ident in MONO + PAIRS:
        for key in RESULTS:
            rows = rows_for(cache, ident, key)
            if "--two" in sys.argv:
                rows = [v for v in rows if len(v["uses"]) + len(v.get("requires", [])) <= 2]
            print(f"\n=== {ident.upper()} {key}: {len(rows)} combos fetched")
            for v in rows[:n]:
                names = [u["card"]["name"] for u in v["uses"]]
                mv = sum(cards.get(x, {}).get("cmc", 0) for x in names)
                gc = [x for x in names if cards.get(x, {}).get("game_changer")]
                req = [r["template"]["name"] for r in v.get("requires", [])]
                prods = [p["feature"]["name"] for p in v["produces"] if ACCEPT[key](p["feature"]["name"])]
                pre = (v.get("easyPrerequisites") or "") + " " + (v.get("notablePrerequisites") or "")
                print(f"  pop {v.get('popularity')}: {' + '.join(names)}"
                      + (f" + [{'; '.join(req)}]" if req else "")
                      + f" | pieces {len(names) + len(req)} mv {mv:g} run {v.get('manaNeeded') or '-'}"
                      + (f" | GC {gc}" if gc else "") + f" | {v.get('identity')} | {prods}"
                      + f" | ${v.get('prices', {}).get('tcgplayer')} | {v['id']}")
                if pre.strip():
                    print(f"      prereq: {' '.join(pre.split())[:220]}")


def rows_for(cache, ident, key):
    seen, rows = set(), []
    for k, q in queries(ident) + queries(ident, " cards=2"):
        if k != key:
            continue
        fn = os.path.join(cache, urllib.parse.quote(q, safe="") + ".json")
        if not os.path.exists(fn):
            continue
        for v in json.load(open(fn)).get("results", []):
            prods = [p["feature"]["name"] for p in v["produces"]]
            if v["id"] in seen or not any(ACCEPT[key](p) for p in prods):
                continue
            seen.add(v["id"])
            rows.append(v)
    rows.sort(key=lambda v: -(v.get("popularity") or 0))
    return rows


def summary(cache):
    """One line per identity and result: the most popular combo, and the best two-piece one without a
    Game Changer, a template or a notable prerequisite (if any among the fetched rows)."""
    cards = load_cards()

    def desc(v):
        names = [u["card"]["name"].split(" // ")[0] for u in v["uses"]]
        req = [r["template"]["name"] for r in v.get("requires", [])]
        gc = [x for x in names if cards.get(x, {}).get("game_changer")]
        price = v.get("prices", {}).get("tcgplayer")
        return (f"{' + '.join(names)}{' + [' + '; '.join(req) + ']' if req else ''}"
                f" ({len(names) + len(req)} pc, pop {v.get('popularity')}, ${price}{', GC' if gc else ''}"
                f"{', setup' if (v.get('notablePrerequisites') or '').strip() else ''})")

    for key in RESULTS:
        print(f"\n## {key}")
        for ident in MONO + PAIRS:
            rows = rows_for(cache, ident, key)
            if not rows:
                print(f"{ident.upper()}: none fetched")
                continue
            two = [v for v in rows if len(v["uses"]) + len(v.get("requires", [])) == 2
                   and not any(cards.get(u["card"]["name"].split(" // ")[0], {}).get("game_changer") for u in v["uses"])]
            own = [v for v in rows if v.get("identity") not in ("C",)]
            print(f"{ident.upper()}: top {desc(rows[0])}")
            print(f"    best 2-piece no-GC: {desc(two[0]) if two else '-'}; n2={len(two)}/{len(rows)}; "
                  f"top coloured: {desc(own[0]) if own else '-'}")


def table(cache):
    """Markdown table: per identity and result, the most popular combo with no Game Changer, the
    most popular two-card one without a Game Changer, and how many two-card combos were fetched."""
    cards = load_cards()

    def short(v):
        names = [u["card"]["name"].split(" // ")[0].split(",")[0] for u in v["uses"]]
        req = [r["template"]["name"] for r in v.get("requires", [])]
        mv = sum(cards.get(u["card"]["name"], cards.get(u["card"]["name"].split(" // ")[0], {})).get("cmc", 0)
                 for u in v["uses"])
        return (f"{' + '.join(names)}{' + [' + '; '.join(req) + ']' if req else ''}"
                f" ({len(names) + len(req)}, mv {mv:g}, ${float(v.get('prices', {}).get('tcgplayer') or 0):.0f})")

    def gc(v):
        return any(cards.get(u["card"]["name"], cards.get(u["card"]["name"].split(" // ")[0], {})).get("game_changer")
                   for u in v["uses"])

    print("| Identity | Result | Most popular without a Game Changer | Best two-card without a Game Changer | Two-card combos |")
    print("| --- | --- | --- | --- | --- |")
    for ident in MONO + PAIRS:
        for key in RESULTS:
            rows = [v for v in rows_for(cache, ident, key) if not gc(v)]
            two = [v for v in rows if len(v["uses"]) + len(v.get("requires", [])) <= 2]
            col2 = [v for v in two if v.get("identity") != "C"]
            print(f"| {ident.upper()} | {key} | {short(rows[0]) if rows else '-'} | "
                  f"{short(col2[0]) if col2 else '-'}{' (colourless: ' + short(two[0]) + ')' if two and (not col2 or two[0] is not col2[0]) and two[0].get('identity') == 'C' else ''} | {len(two)} |")


def pivot(cache):
    """One row per identity, one column per result: the most popular two-card combo without a Game
    Changer whose identity is not colourless (else the most popular combo of any size, marked), and
    in brackets how many two-card combos without a Game Changer were fetched."""
    cards = load_cards()

    def card(n):
        return cards.get(n, cards.get(n.split(" // ")[0], {}))

    def short(v):
        names = [u["card"]["name"].split(" // ")[0].split(",")[0] for u in v["uses"]]
        req = ["[" + r["template"]["name"] + "]" for r in v.get("requires", [])]
        return (f"{' + '.join(names + req)} ({len(names) + len(req)} pc, "
                f"${float(v.get('prices', {}).get('tcgplayer') or 0):.0f})")

    print("| Identity | " + " | ".join(RESULTS) + " |")
    print("| --- |" + " --- |" * len(RESULTS))
    for ident in MONO + PAIRS:
        cells = []
        for key in RESULTS:
            rows = [v for v in rows_for(cache, ident, key) if not any(card(u["card"]["name"]).get("game_changer") for u in v["uses"])]
            two = [v for v in rows if len(v["uses"]) + len(v.get("requires", [])) <= 2]
            col2 = [v for v in two if v.get("identity") != "C"]
            if col2:
                cells.append(f"{short(col2[0])} [{len(two)}]")
            elif rows:
                cells.append(f"none in colour; best: {short(rows[0])} [{len(two)}]")
            else:
                cells.append("-")
        print(f"| {ident.upper()} | " + " | ".join(cells) + " |")


if __name__ == "__main__":
    args = [a for a in sys.argv if not a.startswith("--")]
    cache = args[2] if len(args) > 2 else "/private/tmp/claude-501/s/956531501500/scratchpad/gapcache"
    if sys.argv[1] == "fetch":
        fetch(cache)
    elif sys.argv[1] == "summary":
        summary(cache)
    elif sys.argv[1] == "table":
        table(cache)
    elif sys.argv[1] == "pivot":
        pivot(cache)
    else:
        show(cache, int(args[3]) if len(args) > 3 else 5)
